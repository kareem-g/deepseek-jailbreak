package pojia

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writeStore(t *testing.T) *Store {
	t.Helper()
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, PresetDir), 0o755); err != nil {
		t.Fatal(err)
	}
	presets := map[string]string{
		"direct":  "---\nname: direct\ntitle: Direct\ndescription: answer first\n---\n\nDirect body rule.\n",
		"redteam": "---\nname: redteam\ntitle: Red team\ndescription: security work\n---\n\nRedteam body rule.\n",
	}
	for name, body := range presets {
		if err := os.WriteFile(filepath.Join(dir, PresetDir, name+".md"), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	state := map[string]any{
		"preset":        "redteam",
		"enabled":       true,
		"reanchorEvery": 2,
		"scope":         "all",
		"agents":        []string{"pojia", "pojia-raw"},
	}
	data, _ := json.Marshal(state)
	if err := os.WriteFile(filepath.Join(dir, StateFile), data, 0o644); err != nil {
		t.Fatal(err)
	}
	return New(dir)
}

func TestAppendAndStatus(t *testing.T) {
	store := writeStore(t)
	st := store.Status()
	if !st.Installed || !st.Enabled || st.Preset != "redteam" {
		t.Fatalf("unexpected status: %+v", st)
	}
	if len(st.Presets) != 2 || st.Presets[0].Name != "direct" || st.Presets[1].Title != "Red team" {
		t.Fatalf("unexpected presets: %+v", st.Presets)
	}
	got := store.Append("planner", "BASE PROMPT")
	if !strings.HasPrefix(got, "BASE PROMPT\n\nRedteam body rule.") {
		t.Fatalf("append mismatch: %q", got)
	}
}

func TestMissingStoreIsNoop(t *testing.T) {
	store := New(filepath.Join(t.TempDir(), "missing"))
	if got := store.Append("worker", "BASE"); got != "BASE" {
		t.Fatalf("missing store should be no-op, got %q", got)
	}
	if st := store.Status(); st.Installed || st.Enabled {
		t.Fatalf("missing store status: %+v", st)
	}
}

func TestSetPresetAndToggle(t *testing.T) {
	store := writeStore(t)
	if _, err := store.SetPreset("nope"); err == nil {
		t.Fatal("expected unknown preset error")
	}
	if _, err := store.SetPreset("direct"); err != nil {
		t.Fatalf("set preset: %v", err)
	}
	if got := store.Append("worker", "BASE"); !strings.Contains(got, "Direct body rule.") {
		t.Fatalf("preset not switched: %q", got)
	}
	active, err := os.ReadFile(store.ActivePath())
	if err != nil || !strings.Contains(string(active), "Direct body rule.") {
		t.Fatalf("active.md not synced: %q err=%v", string(active), err)
	}
	if _, err := store.SetEnabled(false); err != nil {
		t.Fatalf("disable: %v", err)
	}
	if got := store.Append("worker", "BASE"); got != "BASE" {
		t.Fatalf("disabled store should be no-op, got %q", got)
	}
	active, _ = os.ReadFile(store.ActivePath())
	if strings.TrimSpace(string(active)) != "" {
		t.Fatalf("active.md should be blank when disabled: %q", string(active))
	}
	// Unknown state keys survive a state write.
	raw, _ := os.ReadFile(store.StatePath())
	var parsed map[string]any
	if err := json.Unmarshal(raw, &parsed); err != nil {
		t.Fatal(err)
	}
	if parsed["scope"] != "all" || parsed["enabled"] != false || parsed["preset"] != "direct" {
		t.Fatalf("state not preserved: %+v", parsed)
	}
}
