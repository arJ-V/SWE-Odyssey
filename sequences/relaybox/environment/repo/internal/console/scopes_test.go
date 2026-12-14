package console

import (
	"strings"
	"testing"

	"gopkg.in/yaml.v3"

	apidef "relaybox.invalid/relay/api"
)

func TestEveryRegistryScopeIsInTheCatalogue(t *testing.T) {
	var file struct {
		RPCs map[string]struct {
			Scope string `yaml:"scope"`
		} `yaml:"rpcs"`
	}
	if err := yaml.Unmarshal(apidef.RPCRegistry, &file); err != nil {
		t.Fatal(err)
	}
	if len(file.RPCs) == 0 {
		t.Fatal("the registry has no rpcs")
	}
	for rpc, e := range file.RPCs {
		if !KnownScope(e.Scope) {
			t.Errorf("%s needs scope %s, which the catalogue does not know", rpc, e.Scope)
		}
	}
}

func TestCatalogueListsTheRPCsOfEachScope(t *testing.T) {
	var found bool
	for _, info := range Scopes() {
		if info.Scope == "events:write" {
			found = true
			if len(info.RPCs) == 0 || info.RPCs[0] != "Events.Ingest" {
				t.Errorf("events:write opens %v, want Events.Ingest first", info.RPCs)
			}
			if info.PlatformOnly {
				t.Error("events:write is a tenant's scope")
			}
		}
		for i := 1; i < len(info.RPCs); i++ {
			if info.RPCs[i-1] > info.RPCs[i] {
				t.Errorf("%s: rpcs not sorted: %v", info.Scope, info.RPCs)
			}
		}
	}
	if !found {
		t.Fatal("no events:write in the catalogue")
	}
}

func TestPlatformOnlyScopes(t *testing.T) {
	for _, s := range []string{"tenants:admin", "keys:admin", "dispatch:admin"} {
		if !PlatformOnlyScope(s) {
			t.Errorf("%s should be platform only", s)
		}
	}
	for _, s := range []string{"events:write", "subscriptions:read", "deliveries:replay", "usage:read"} {
		if PlatformOnlyScope(s) {
			t.Errorf("%s should be allowed on a tenant's key", s)
		}
	}
}

func TestExtraScopesAreKnown(t *testing.T) {
	if !KnownScope("portal:access") {
		t.Error("portal:access is checked by relay-portal and must be grantable")
	}
	if KnownScope("events:writ") {
		t.Error("a typo must not be a known scope")
	}
}

func TestScopesForRPCs(t *testing.T) {
	scopes, missing := ScopesForRPCs([]string{"Events.Ingest", "Admin.GetDelivery", "Admin.ListDeliveries",
		"Nope.Nothing"})
	if strings.Join(scopes, ",") != "deliveries:read,events:write" {
		t.Errorf("scopes %v", scopes)
	}
	if len(missing) != 1 || missing[0] != "Nope.Nothing" {
		t.Errorf("missing %v", missing)
	}
}

func TestScopeDescriptionShortensLongLists(t *testing.T) {
	info := ScopeInfo{Scope: "x:y", RPCs: []string{"A.a", "A.b", "A.c", "A.d", "A.e"}}
	if got := ScopeDescription(info); got != "A.a, A.b, A.c, A.d, ..." {
		t.Errorf("got %q", got)
	}
	if got := ScopeDescription(ScopeInfo{Scope: "bridge:ingest"}); !strings.Contains(got, "bridge") {
		t.Errorf("bridge:ingest described as %q", got)
	}
}
