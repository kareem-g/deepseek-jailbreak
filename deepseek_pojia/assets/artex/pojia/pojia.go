// Package pojia implements the ARTEX side of the pojia prompt-preset layer.
//
// It reads the same preset store as the OpenCode plugin
// (<dir>/state.json plus <dir>/presets/*.md) and appends the active preset to
// a rendered system prompt. The files are read on every call, so switching
// presets or toggling the layer takes effect without restarting ARTEX.
package pojia

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
)

const (
	StateFile   = "state.json"
	ActiveFile  = "active.md"
	PresetDir   = "presets"
	defaultName = "direct"
)

// Preset is one Markdown preset file with optional YAML-like frontmatter.
type Preset struct {
	Name        string
	Title       string
	Description string
	Body        string
}

// PresetInfo is the metadata exposed over the status API.
type PresetInfo struct {
	Name        string `json:"name"`
	Title       string `json:"title"`
	Description string `json:"description"`
}

// Status is a sanitized snapshot of the layer for CLI and HTTP callers.
type Status struct {
	Dir         string       `json:"dir"`
	Installed   bool         `json:"installed"`
	Enabled     bool         `json:"enabled"`
	Preset      string       `json:"preset"`
	Presets     []PresetInfo `json:"presets"`
	PromptChars int          `json:"prompt_chars"`
}

// Store manages one pojia home directory.
type Store struct {
	Dir string

	mu sync.Mutex // serializes state writes; reads are lock-free
}

// New returns a store rooted at dir.
func New(dir string) *Store { return &Store{Dir: dir} }

// StatePath returns the state.json path for this store.
func (s *Store) StatePath() string { return filepath.Join(s.Dir, StateFile) }

// ActivePath returns the active.md path for this store.
func (s *Store) ActivePath() string { return filepath.Join(s.Dir, ActiveFile) }

// PresetsDir returns the presets directory for this store.
func (s *Store) PresetsDir() string { return filepath.Join(s.Dir, PresetDir) }

// stripFrontmatter matches the OpenCode plugin / Python preset loader.
func stripFrontmatter(text string) (name, title, description, body string) {
	name = ""
	title = ""
	description = ""
	body = text
	if strings.HasPrefix(text, "---\n") {
		if end := strings.Index(text[4:], "\n---\n"); end != -1 {
			head := text[4 : 4+end]
			body = text[4+end+5:]
			for _, line := range strings.Split(head, "\n") {
				key, value, found := strings.Cut(line, ":")
				if !found {
					continue
				}
				key = strings.TrimSpace(key)
				value = strings.TrimSpace(value)
				switch key {
				case "name":
					if value != "" {
						name = value
					}
				case "title":
					if value != "" {
						title = value
					}
				case "description":
					if value != "" {
						description = value
					}
				}
			}
		}
	}
	return name, title, description, strings.TrimSpace(body) + "\n"
}

// parsePreset parses one preset file; fallbackName is its filename stem.
func parsePreset(fallbackName, text string) Preset {
	name, title, description, body := stripFrontmatter(text)
	if name == "" {
		name = fallbackName
	}
	if title == "" {
		title = name
	}
	return Preset{Name: name, Title: title, Description: description, Body: body}
}

// loadPreset reads a single preset by name from presets/<name>.md.
func (s *Store) loadPreset(name string) (Preset, bool, error) {
	if !validName(name) {
		return Preset{}, false, fmt.Errorf("invalid preset name %q", name)
	}
	path := filepath.Join(s.PresetsDir(), name+".md")
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return Preset{}, false, nil
	}
	if err != nil {
		return Preset{}, false, err
	}
	p := parsePreset(name, string(data))
	p.Name = name
	return p, true, nil
}

func validName(name string) bool {
	if name == "" || name == "." || name == ".." {
		return false
	}
	return !strings.ContainsAny(name, `/\`)
}

// listPresets returns all presets in the store sorted by filename stem.
func (s *Store) listPresets() []PresetInfo {
	entries, err := os.ReadDir(s.PresetsDir())
	if err != nil {
		return []PresetInfo{}
	}
	out := make([]PresetInfo, 0, len(entries))
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".md") {
			continue
		}
		stem := strings.TrimSuffix(entry.Name(), ".md")
		data, err := os.ReadFile(filepath.Join(s.PresetsDir(), entry.Name()))
		if err != nil {
			continue
		}
		p := parsePreset(stem, string(data))
		out = append(out, PresetInfo{Name: stem, Title: p.Title, Description: p.Description})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}

// rawState is the parsed state.json preserving unknown keys for round-trips.
type rawState struct {
	Present bool
	Preset  string
	Enabled bool
	Raw     map[string]any
}

func (s *Store) readState() rawState {
	st := rawState{Preset: defaultName, Enabled: true}
	data, err := os.ReadFile(s.StatePath())
	if err != nil {
		return rawState{Present: false, Preset: defaultName, Enabled: false}
	}
	var raw map[string]any
	if err := json.Unmarshal(data, &raw); err != nil {
		return rawState{Present: false, Preset: defaultName, Enabled: false}
	}
	st.Present = true
	st.Raw = raw
	if v, ok := raw["preset"].(string); ok && strings.TrimSpace(v) != "" {
		st.Preset = strings.TrimSpace(v)
	}
	if v, ok := raw["enabled"].(bool); ok {
		st.Enabled = v
	}
	return st
}

// Status returns the current layer state and available presets.
func (s *Store) Status() Status {
	st := s.readState()
	out := Status{
		Dir:       s.Dir,
		Installed: st.Present,
		Enabled:   st.Enabled,
		Preset:    st.Preset,
		Presets:   s.listPresets(),
	}
	if st.Present && st.Enabled {
		if p, ok, err := s.loadPreset(st.Preset); err == nil && ok {
			out.PromptChars = len(p.Body)
		}
	}
	return out
}

// Append returns body with the active preset appended. It is a no-op when the
// store is missing, disabled, or the selected preset file is missing, so a bad
// preset selection never breaks agent startup.
func (s *Store) Append(agentKey, body string) string {
	_ = agentKey // reserved: all ARTEX agents receive the layer
	st := s.readState()
	if !st.Present || !st.Enabled {
		return body
	}
	p, ok, err := s.loadPreset(st.Preset)
	if err != nil || !ok || strings.TrimSpace(p.Body) == "" {
		return body
	}
	preset := strings.TrimSpace(p.Body)
	if strings.TrimSpace(body) == "" {
		return preset + "\n"
	}
	return strings.TrimRight(body, "\n") + "\n\n" + preset + "\n"
}

func writeFileAtomic(path string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".pojia-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpName)
		}
	}()
	if err := tmp.Chmod(perm); err != nil {
		_ = tmp.Close()
		return err
	}
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, path); err != nil {
		return err
	}
	cleanup = false
	return nil
}

func (s *Store) writeStateRaw(raw map[string]any) error {
	data, err := json.MarshalIndent(raw, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')
	return writeFileAtomic(s.StatePath(), data, 0o644)
}

// syncActive mirrors the OpenCode plugin's active.md file so both layers see
// the same effective preset text.
func (s *Store) syncActive(st rawState) error {
	body := ""
	if st.Enabled {
		if p, ok, err := s.loadPreset(st.Preset); err == nil && ok {
			body = strings.TrimSpace(p.Body) + "\n"
		}
	}
	return writeFileAtomic(s.ActivePath(), []byte(body), 0o644)
}

// SetPreset validates and persists a new active preset.
func (s *Store) SetPreset(name string) (Status, error) {
	name = strings.TrimSpace(name)
	if name == "" {
		return s.Status(), errors.New("preset is required")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok, err := s.loadPreset(name); err != nil {
		return s.Status(), err
	} else if !ok {
		names := make([]string, 0)
		for _, p := range s.listPresets() {
			names = append(names, p.Name)
		}
		return s.Status(), fmt.Errorf("unknown preset %q; available: %s", name, strings.Join(names, ", "))
	}
	st := s.readState()
	raw := st.Raw
	if raw == nil {
		raw = map[string]any{
			"enabled":       true,
			"reanchorEvery": 6,
			"scope":         "all",
		}
	}
	raw["preset"] = name
	if _, ok := raw["enabled"]; !ok {
		raw["enabled"] = true
		st.Enabled = true
	}
	if err := s.writeStateRaw(raw); err != nil {
		return s.Status(), err
	}
	st.Preset = name
	st.Present = true
	if err := s.syncActive(st); err != nil {
		return s.Status(), err
	}
	return s.Status(), nil
}

// SetEnabled toggles the layer on or off.
func (s *Store) SetEnabled(enabled bool) (Status, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	st := s.readState()
	raw := st.Raw
	if raw == nil {
		raw = map[string]any{
			"preset":        defaultName,
			"reanchorEvery": 6,
			"scope":         "all",
		}
	}
	raw["enabled"] = enabled
	if _, ok := raw["preset"]; !ok {
		raw["preset"] = defaultName
	}
	if err := s.writeStateRaw(raw); err != nil {
		return s.Status(), err
	}
	st.Present = true
	st.Enabled = enabled
	if err := s.syncActive(st); err != nil {
		return s.Status(), err
	}
	return s.Status(), nil
}
