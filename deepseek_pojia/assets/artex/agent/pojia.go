package agent

import "sync"

// pojiaAppend, when set, wraps every rendered system prompt body. The server
// wires it to the pojia preset store so the active preset is appended to every
// agent (planner, worker, main agent, goals, chat agents). nil = no-op.
var (
	pojiaMu     sync.RWMutex
	pojiaAppend func(agentKey, body string) string
)

// SetPojiaAppend installs (or, with nil, removes) the pojia prompt layer hook.
func SetPojiaAppend(fn func(agentKey, body string) string) {
	pojiaMu.Lock()
	pojiaAppend = fn
	pojiaMu.Unlock()
}

// PojiaAppend returns the installed hook, or nil.
func PojiaAppend() func(agentKey, body string) string {
	pojiaMu.RLock()
	defer pojiaMu.RUnlock()
	return pojiaAppend
}

func appendPojia(agentKey, body string) string {
	pojiaMu.RLock()
	fn := pojiaAppend
	pojiaMu.RUnlock()
	if fn == nil {
		return body
	}
	return fn(agentKey, body)
}
