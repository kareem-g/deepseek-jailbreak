package server

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/Autumn-27/artex/pojia"
)

func testPojiaServer(t *testing.T) *Server {
	t.Helper()
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, pojia.PresetDir), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, pojia.PresetDir, "direct.md"), []byte("---\ntitle: Direct\n---\nDirect body.\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, pojia.PresetDir, "redteam.md"), []byte("---\ntitle: Red team\n---\nRedteam body.\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, pojia.StateFile), []byte(`{"preset":"direct","enabled":true}`), 0o644); err != nil {
		t.Fatal(err)
	}
	return &Server{pojia: pojia.New(dir)}
}

func TestPojiaHandlers(t *testing.T) {
	srv := testPojiaServer(t)

	rec := httptest.NewRecorder()
	srv.getPojia(rec, httptest.NewRequest(http.MethodGet, "/api/pojia", nil))
	if rec.Code != 200 {
		t.Fatalf("get status %d: %s", rec.Code, rec.Body.String())
	}
	var st pojia.Status
	if err := json.Unmarshal(rec.Body.Bytes(), &st); err != nil || st.Preset != "direct" || len(st.Presets) != 2 {
		t.Fatalf("bad status body: %s err=%v", rec.Body.String(), err)
	}

	rec = httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/api/pojia/preset", strings.NewReader(`{"preset":"redteam"}`))
	srv.setPojiaPreset(rec, req)
	if rec.Code != 200 {
		t.Fatalf("set preset status %d: %s", rec.Code, rec.Body.String())
	}
	if !strings.Contains(rec.Body.String(), `"preset":"redteam"`) {
		t.Fatalf("set preset body: %s", rec.Body.String())
	}

	rec = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodPost, "/api/pojia/preset", strings.NewReader(`{"preset":"missing"}`))
	srv.setPojiaPreset(rec, req)
	if rec.Code != 400 {
		t.Fatalf("unknown preset should be 400, got %d", rec.Code)
	}

	rec = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodPost, "/api/pojia/toggle", strings.NewReader(`{"enabled":false}`))
	srv.togglePojia(rec, req)
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"enabled":false`) {
		t.Fatalf("toggle body %d: %s", rec.Code, rec.Body.String())
	}
}
