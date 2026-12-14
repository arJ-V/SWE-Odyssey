package console

import (
	"sort"
	"strings"
	"sync"

	"gopkg.in/yaml.v3"

	apidef "relaybox.invalid/relay/api"
)

// The scope catalogue: every scope some rpc of api/rpc_registry.yaml requires, with the rpcs that
// require it. A key's scopes must come from it, so a typo cannot make a key that silently opens
// nothing. Scopes outside the registry that the platform itself checks (the bridge's v0 scope) are
// listed in extraScopes.

// ScopeInfo is one scope of the catalogue.
type ScopeInfo struct {
	Scope        string
	RPCs         []string // registry keys ("Events.Ingest"), sorted
	PlatformOnly bool     // only a platform key may carry it
}

// extraScopes are checked outside the gRPC registry.
var extraScopes = map[string]string{
	"bridge:ingest": "the v0 HTTP bridge (POST /v0/events:batch)",
	"portal:access": "the customer portal (relay-portal)",
}

// platformOnly are the scopes a tenant's key never carries: they act across tenants or on the
// platform itself.
var platformOnly = map[string]bool{
	"tenants:admin":   true,
	"dispatch:admin":  true,
	"keys:admin":      true,
	"endpoints:admin": true,
}

var (
	catalogueOnce sync.Once
	catalogue     map[string]*ScopeInfo
)

func loadCatalogue() {
	catalogue = map[string]*ScopeInfo{}
	var file struct {
		RPCs map[string]struct {
			Scope string `yaml:"scope"`
		} `yaml:"rpcs"`
	}
	// The registry is checked by the gate and by auth.LoadRegistry at startup; a parse error here
	// leaves only the extra scopes, and every key change then fails loudly on its scopes.
	if err := yaml.Unmarshal(apidef.RPCRegistry, &file); err == nil {
		for rpc, e := range file.RPCs {
			info := catalogue[e.Scope]
			if info == nil {
				info = &ScopeInfo{Scope: e.Scope, PlatformOnly: platformOnly[e.Scope]}
				catalogue[e.Scope] = info
			}
			info.RPCs = append(info.RPCs, rpc)
		}
	}
	for scope := range extraScopes {
		if catalogue[scope] == nil {
			catalogue[scope] = &ScopeInfo{Scope: scope, PlatformOnly: platformOnly[scope]}
		}
	}
	for _, info := range catalogue {
		sort.Strings(info.RPCs)
	}
}

// KnownScope reports whether scope is in the catalogue.
func KnownScope(scope string) bool {
	catalogueOnce.Do(loadCatalogue)
	_, ok := catalogue[scope]
	return ok
}

// PlatformOnlyScope reports whether only a platform key may carry scope.
func PlatformOnlyScope(scope string) bool { return platformOnly[scope] }

// Scopes is the catalogue, sorted by scope.
func Scopes() []ScopeInfo {
	catalogueOnce.Do(loadCatalogue)
	out := make([]ScopeInfo, 0, len(catalogue))
	for _, info := range catalogue {
		out = append(out, *info)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Scope < out[j].Scope })
	return out
}

// ScopeDescription is a one-line description of a scope for `relayctl keys scopes-list`.
func ScopeDescription(info ScopeInfo) string {
	if d, ok := extraScopes[info.Scope]; ok {
		return d
	}
	if len(info.RPCs) == 0 {
		return ""
	}
	if len(info.RPCs) <= 4 {
		return strings.Join(info.RPCs, ", ")
	}
	return strings.Join(info.RPCs[:4], ", ") + ", ..."
}

// ScopesForRPCs returns the smallest scope set that opens every rpc named (registry keys). An
// unknown rpc is reported in missing.
func ScopesForRPCs(rpcs []string) (scopes, missing []string) {
	catalogueOnce.Do(loadCatalogue)
	byRPC := map[string]string{}
	for scope, info := range catalogue {
		for _, rpc := range info.RPCs {
			byRPC[rpc] = scope
		}
	}
	seen := map[string]bool{}
	for _, rpc := range rpcs {
		scope, ok := byRPC[rpc]
		if !ok {
			missing = append(missing, rpc)
			continue
		}
		if !seen[scope] {
			seen[scope] = true
			scopes = append(scopes, scope)
		}
	}
	sort.Strings(scopes)
	return scopes, missing
}
