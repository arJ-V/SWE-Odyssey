// Package auth is the API's first interceptor: it finds the rpc in the registry
// (api/rpc_registry.yaml), denies an rpc that has none, and checks the caller's key and its
// scope (ADR 0005).
package auth

import (
	"fmt"
	"strings"

	"gopkg.in/yaml.v3"
)

// Entry is one rpc's registry entry.
type Entry struct {
	Scope          string `yaml:"scope"`
	Idempotent     bool   `yaml:"idempotent"`
	SealedResponse bool   `yaml:"sealed_response"`
}

// Registry is api/rpc_registry.yaml.
type Registry struct {
	entries map[string]Entry
}

// LoadRegistry parses the registry.
func LoadRegistry(raw []byte) (*Registry, error) {
	var file struct {
		RPCs map[string]Entry `yaml:"rpcs"`
	}
	if err := yaml.Unmarshal(raw, &file); err != nil {
		return nil, fmt.Errorf("rpc registry: %w", err)
	}
	for name, e := range file.RPCs {
		if e.Scope == "" {
			return nil, fmt.Errorf("rpc registry: %s has no scope", name)
		}
	}
	return &Registry{entries: file.RPCs}, nil
}

// Name is an rpc's registry key: "/relay.v1.Events/Ingest" -> "Events.Ingest".
func Name(fullMethod string) string {
	service, method, ok := strings.Cut(strings.TrimPrefix(fullMethod, "/"), "/")
	if !ok {
		return fullMethod
	}
	return strings.TrimPrefix(service, "relay.v1.") + "." + method
}

// Lookup finds an rpc's entry by its full method name.
func (r *Registry) Lookup(fullMethod string) (Entry, bool) {
	e, ok := r.entries[Name(fullMethod)]
	return e, ok
}
