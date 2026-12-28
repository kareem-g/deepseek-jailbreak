package agent

import (
	"testing"
)

func TestRenderSystemPojiaAppend(t *testing.T) {
	t.Cleanup(func() { SetPojiaAppend(nil) })

	SetPojiaAppend(func(agentKey, body string) string {
		return body + "\n\nPRESET:" + agentKey
	})
	if got := renderSystem("worker", "WORKER {{.WorkerName}}", WorkerVars{WorkerName: "w1"}); got != "WORKER w1\n\nPRESET:worker" {
		t.Fatalf("hook result: %q", got)
	}
	// A broken DB template falls back to the default and still gets the layer.
	SetPojiaAppend(nil)
	SetPromptOverride(func(string) (string, bool) { return "{{.Broken}}", true })
	t.Cleanup(func() { SetPromptOverride(nil) })
	SetPojiaAppend(func(agentKey, body string) string { return body + "|POJIA" })
	if got := renderSystem("planner", "DEF {{.Goal}}", PlannerVars{Goal: "g"}); got != "DEF g|POJIA" {
		t.Fatalf("fallback hook result: %q", got)
	}
}
