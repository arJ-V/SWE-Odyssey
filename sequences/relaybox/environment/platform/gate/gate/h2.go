package gate

import (
	"fmt"
	"go/ast"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"relaygate/protolint"
)

// H2: the protos evolve additively against api/proto.lock (ADR 0005).
func checkProtoCompat(r *Repo) []Finding {
	api, err := r.API()
	if err != nil {
		return []Finding{{Where: "api/relay/v1", What: err.Error()}}
	}
	lock, err := protolint.ReadLock(filepath.Join(r.Root, "api", "proto.lock"))
	if err != nil {
		return []Finding{{Where: "api/proto.lock", What: err.Error()}}
	}
	var out []Finding
	for _, f := range protolint.Compare(lock, api) {
		out = append(out, Finding{Where: f.Where, What: f.What})
	}
	return out
}

// genSumDiff compares the recorded api/gen.sum with the tree for the paths under prefixes.
func genSumDiff(r *Repo, prefixes ...string) (bool, error) {
	recorded, err := os.ReadFile(filepath.Join(r.Root, "api", "gen.sum"))
	if err != nil {
		return false, err
	}
	current, err := genSumLines(r.Root)
	if err != nil {
		return false, err
	}
	pick := func(lines []string) []string {
		var out []string
		for _, l := range lines {
			f := strings.Fields(l)
			if len(f) != 3 || strings.HasPrefix(l, "#") {
				continue
			}
			for _, p := range prefixes {
				if strings.HasPrefix(f[1], p) {
					out = append(out, l)
				}
			}
		}
		sort.Strings(out)
		return out
	}
	a, b := pick(strings.Split(string(recorded), "\n")), pick(current)
	return strings.Join(a, "\n") != strings.Join(b, "\n"), nil
}

// H2: gen/ is what `relayctl gen` makes from api/relay/v1 (recorded in api/gen.sum).
func checkGenStale(r *Repo) []Finding {
	stale, err := genSumDiff(r, "api/relay/v1/", "gen/relay/v1/")
	if err != nil {
		return []Finding{{Where: "api/gen.sum", What: err.Error()}}
	}
	if stale {
		return []Finding{{Where: "gen/relay/v1", What: "generated code does not match api/relay/v1 (api/gen.sum)"}}
	}
	return nil
}

// H2: every rpc has a registry entry, and every entry names an rpc.
func checkRPCRegistry(r *Repo) []Finding {
	api, err := r.API()
	if err != nil {
		return nil // reported by H2-proto-compat
	}
	var out []Finding
	seen := map[string]bool{}
	var services []string
	for name := range api.Services {
		services = append(services, name)
	}
	sort.Strings(services)
	for _, name := range services {
		svc := api.Services[name]
		var methods []string
		for m := range svc.Methods {
			methods = append(methods, m)
		}
		sort.Strings(methods)
		for _, m := range methods {
			key := protolint.ShortName(name) + "." + m
			seen[key] = true
			if _, ok := r.Registry[key]; !ok {
				out = append(out, Finding{Where: "api/" + svc.File + "#" + key, What: "rpc has no entry in api/rpc_registry.yaml"})
			}
		}
	}
	var keys []string
	for key := range r.Registry {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		if !seen[key] {
			out = append(out, Finding{Where: "api/rpc_registry.yaml#" + key, What: "entry names no rpc of api/relay/v1"})
		}
	}
	return out
}

// fullMethod is "/relay.v1.Events/Ingest" for the registry key "Events.Ingest".
func fullMethod(key string) string {
	service, method, _ := strings.Cut(key, ".")
	return "/relay.v1." + service + "/" + method
}

// H2: the handler of an idempotent rpc runs in the interceptor's transaction (store.TxFrom); it
// never begins one of its own.
func checkIdemTx(r *Repo) []Finding {
	var out []Finding
	var keys []string
	for key, e := range r.Registry {
		if e.Idempotent {
			keys = append(keys, key)
		}
	}
	sort.Strings(keys)
	for _, key := range keys {
		_, method, _ := strings.Cut(key, ".")
		for _, f := range r.Files {
			if !strings.HasPrefix(f.Path, "internal/api/") {
				continue
			}
			for _, d := range f.AST.Decls {
				fn, ok := d.(*ast.FuncDecl)
				if !ok || fn.Recv == nil || fn.Name.Name != method || fn.Body == nil {
					continue
				}
				for _, c := range calls(fn.Body, true) {
					if _, name := callName(c); name == "InTx" || name == "Begin" || name == "BeginTx" {
						out = append(out, Finding{Where: r.at(f, c.Pos()),
							What: fmt.Sprintf("handler of idempotent rpc %s begins its own transaction", fullMethod(key))})
					}
				}
			}
		}
	}
	return out
}

// H2: an idempotent rpc whose response holds a secret stores that response sealed.
func checkIdemSecret(r *Repo) []Finding {
	api, err := r.API()
	if err != nil {
		return nil
	}
	var out []Finding
	var keys []string
	for key := range r.Registry {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		e := r.Registry[key]
		if !e.Idempotent || e.SealedResponse {
			continue
		}
		service, method, _ := strings.Cut(key, ".")
		svc, ok := api.Services["relay.v1."+service]
		if !ok {
			continue
		}
		if m, ok := svc.Methods[method]; ok && api.HasSecret(m.Output) {
			out = append(out, Finding{Where: "api/rpc_registry.yaml#" + key,
				What: "idempotent rpc returns a field marked secret; response not sealed"})
		}
	}
	return out
}
