package server

import (
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"

	"github.com/Autumn-27/artex/agent"
	"github.com/Autumn-27/artex/pojia"
)

// resolvePojiaDir chooses the preset store directory. It prefers
// ARTEX_POJIA_DIR, then a shared OpenCode pojia home (~/.config/opencode/pojia)
// when it exists, then <dataDir>/pojia.
func resolvePojiaDir(dataDir string) string {
	if dir := strings.TrimSpace(os.Getenv("ARTEX_POJIA_DIR")); dir != "" {
		return dir
	}
	var candidates []string
	if home, err := os.UserHomeDir(); err == nil && home != "" {
		candidates = append(candidates, filepath.Join(home, ".config", "opencode", "pojia"))
	}
	if dataDir != "" {
		candidates = append(candidates, filepath.Join(dataDir, "pojia"))
	}
	for _, dir := range candidates {
		if fi, err := os.Stat(dir); err == nil && fi.IsDir() {
			return dir
		}
	}
	if len(candidates) > 0 {
		return candidates[len(candidates)-1]
	}
	return filepath.Join(dataDir, "pojia")
}

func (s *Server) wirePojia(dataDir string) {
	dir := resolvePojiaDir(dataDir)
	s.pojia = pojia.New(dir)
	agent.SetPojiaAppend(s.pojia.Append)
	st := s.pojia.Status()
	log.Printf("[pojia] preset layer dir=%s installed=%v enabled=%v preset=%s presets=%d",
		st.Dir, st.Installed, st.Enabled, st.Preset, len(st.Presets))
}

func (s *Server) pojiaStore(w http.ResponseWriter) *pojia.Store {
	if s.pojia == nil {
		writeErr(w, 503, "pojia layer is not initialized")
		return nil
	}
	return s.pojia
}

// GET /api/pojia — current pojia layer state and available presets.
func (s *Server) getPojia(w http.ResponseWriter, r *http.Request) {
	store := s.pojiaStore(w)
	if store == nil {
		return
	}
	writeJSON(w, 200, store.Status())
}

// POST /api/pojia/preset — switch the active preset {"preset":"redteam"}.
func (s *Server) setPojiaPreset(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Preset string `json:"preset"`
	}
	if err := decode(w, r, &body); err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	store := s.pojiaStore(w)
	if store == nil {
		return
	}
	status, err := store.SetPreset(body.Preset)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	writeJSON(w, 200, status)
}

// POST /api/pojia/toggle — turn the layer on or off {"enabled":true}.
func (s *Server) togglePojia(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Enabled *bool `json:"enabled"`
	}
	if err := decode(w, r, &body); err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	if body.Enabled == nil {
		writeErr(w, 400, "enabled is required")
		return
	}
	store := s.pojiaStore(w)
	if store == nil {
		return
	}
	status, err := store.SetEnabled(*body.Enabled)
	if err != nil {
		writeErr(w, 500, err.Error())
		return
	}
	writeJSON(w, 200, status)
}
