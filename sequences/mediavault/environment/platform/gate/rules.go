package main

// The house rules (docs/adr/ in the repository):
//
//	H1-profiles          ADR 0001  every rendition kind is declared by a profile; retired kinds stay retired
//	H2-keys              ADR 0002  object keys are built and taken apart only in the keys module
//	H3-transitions       ADR 0003  an asset's state changes only through transition()
//	H4-content-identity  ADR 0004  the storage ETag is never a content identity
//	H5-pointers          ADR 0005  the rendition machine carries pointers, not payloads
//	H6-key-grants        ADR 0006  access to an encrypted bucket comes with a grant on its key
//	H7-release-steps     ADR 0011  release steps are numbered modules with a run() and a description

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

type finding struct {
	Rule  string `json:"rule"`
	Where string `json:"where"`
	What  string `json:"what"`
}

type rule struct {
	id      string
	summary string
	check   func(*repoView) []finding
}

var allRules = []rule{
	{"H1-profiles", "every rendition kind has a complete profile; retired kinds are not mentioned (ADR 0001)", checkProfiles},
	{"H2-keys", "object keys are built and parsed only in the keys module (ADR 0002)", checkKeys},
	{"H3-transitions", "state changes only through transition(), with its version condition (ADR 0003)", checkTransitions},
	{"H4-content-identity", "no ETag outside multipart completion (ADR 0004)", checkETags},
	{"H5-pointers", "machine tasks keep only kind and status of a result (ADR 0005)", checkPointers},
	{"H6-key-grants", "object access to an encrypted bucket comes with the key grant (ADR 0006)", checkKeyGrants},
	{"H7-release-steps", "release steps are NNNN_<name>.py with a description and run(), numbers unique (ADR 0011)", checkReleaseSteps},
}

type pyFile struct {
	rel  string
	toks []token
	text string
}

type repoView struct {
	root   string
	cfg    any
	cfgErr error
	py     []pyFile // the code directories of gate/config.yaml, plus bin/
}

func loadRepo(root string) *repoView {
	v := &repoView{root: root}
	data, err := os.ReadFile(filepath.Join(root, "gate", "config.yaml"))
	if err != nil {
		v.cfgErr = err
		return v
	}
	v.cfg, v.cfgErr = yamlLoad(string(data))
	if v.cfgErr != nil {
		return v
	}
	for _, dir := range yStrings(yGet(v.cfg, "code_dirs")) {
		filepath.Walk(filepath.Join(root, dir), func(p string, info os.FileInfo, err error) error {
			if err != nil || info.IsDir() || !strings.HasSuffix(p, ".py") || strings.Contains(p, "__pycache__") {
				return nil
			}
			v.addPy(p)
			return nil
		})
	}
	entries, _ := os.ReadDir(filepath.Join(root, "bin"))
	for _, e := range entries {
		if !e.IsDir() {
			v.addPy(filepath.Join(root, "bin", e.Name()))
		}
	}
	sort.Slice(v.py, func(i, j int) bool { return v.py[i].rel < v.py[j].rel })
	return v
}

func (v *repoView) addPy(p string) {
	data, err := os.ReadFile(p)
	if err != nil {
		return
	}
	rel, _ := filepath.Rel(v.root, p)
	v.py = append(v.py, pyFile{rel: filepath.ToSlash(rel), toks: tokenize(string(data)), text: string(data)})
}

func (v *repoView) setting(name string) string {
	s, _ := yString(yGet(v.cfg, name))
	return s
}

func at(rel string, line int) string { return fmt.Sprintf("%s:%d", rel, line) }

// docstrings: string tokens that make up a whole statement (a module, class or function docstring;
// a bare string statement anywhere else is treated the same).
func docstrings(toks []token) map[int]bool {
	out := map[int]bool{}
	for i, t := range toks {
		if t.kind != tString || t.depth != 0 {
			continue
		}
		if (i == 0 || toks[i-1].kind == tNewline) && (i+1 == len(toks) || toks[i+1].kind == tNewline) {
			out[i] = true
		}
	}
	return out
}

// --- H1 ----------------------------------------------------------------------------------------

var profileRequired = []string{"handler", "catalog_field", "content_type", "retention"}
var retentionClasses = []string{"standard", "short", "legacy"}
var mediaTypes = []string{"video", "image", "audio"}

const runtimeReader = `
import importlib.util, json, pathlib, sys
repo = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("_gate_profiles", repo / "common" / "profiles.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
out = {}
for path in sorted((repo / "profiles").glob("*.yaml")):
    try:
        out[path.name] = {"ok": module.parse(path.read_text())}
    except Exception as exc:
        out[path.name] = {"error": str(exc)}
print(json.dumps(out))
`

func runtimeProfiles(root string) (map[string]map[string]any, error) {
	cmd := exec.Command("python3", "-I", "-B", "-c", runtimeReader, root)
	cmd.Dir = root
	var stdout, stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("%v: %s", err, strings.TrimSpace(stderr.String()))
	}
	out := map[string]map[string]any{}
	if err := json.Unmarshal(stdout.Bytes(), &out); err != nil {
		return nil, err
	}
	return out, nil
}

func canonical(v any) string {
	data, _ := json.Marshal(v)
	var back any
	json.Unmarshal(data, &back)
	data, _ = json.Marshal(back)
	return string(data)
}

var defName = regexp.MustCompile(`(?m)^def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(`)

func checkProfiles(v *repoView) []finding {
	const rid = "H1-profiles"
	var out []finding
	handlersRel := v.setting("render_handlers")
	handlerText, _ := os.ReadFile(filepath.Join(v.root, handlersRel))
	functions := map[string]bool{}
	for _, m := range defName.FindAllStringSubmatch(string(handlerText), -1) {
		functions[m[1]] = true
	}
	runtime, rtErr := runtimeProfiles(v.root)
	if rtErr != nil {
		out = append(out, finding{rid, "common/profiles.py", fmt.Sprintf("the functions' profile reader does not run: %v", rtErr)})
	}
	files, _ := filepath.Glob(filepath.Join(v.root, "profiles", "*.yaml"))
	sort.Strings(files)
	used, fields, kinds := map[string]bool{}, map[string]string{}, map[string]bool{}
	var retired []string
	for _, p := range files {
		stem := strings.TrimSuffix(filepath.Base(p), ".yaml")
		where := "profiles/" + filepath.Base(p)
		data, _ := os.ReadFile(p)
		doc, err := yamlLoad(string(data))
		if err != nil {
			out = append(out, finding{rid, where, "is not valid YAML"})
			continue
		}
		if stem == "retired" {
			retired = yStrings(yGet(doc, "retired"))
			continue
		}
		m, ok := doc.(ymap)
		if !ok {
			out = append(out, finding{rid, where, "is not a mapping"})
			continue
		}
		kinds[stem] = true
		if k, ok := m["kind"]; ok && fmt.Sprint(k) != stem {
			out = append(out, finding{rid, where, fmt.Sprintf("declares kind %q but is named %s", fmt.Sprint(k), stem)})
		}
		for _, name := range profileRequired {
			if s, ok := yString(m[name]); !ok || strings.TrimSpace(s) == "" {
				out = append(out, finding{rid, where, "has no " + name})
			}
		}
		if runtime != nil {
			got, ok := runtime[filepath.Base(p)]
			if !ok || got["ok"] == nil || canonical(got["ok"]) != canonical(doc) {
				out = append(out, finding{rid, where, "reads differently in the functions (common/profiles.py) than as YAML"})
			}
		}
		if handler, ok := yString(m["handler"]); ok {
			used[handler] = true
			if !functions[handler] {
				out = append(out, finding{rid, where, fmt.Sprintf("names handler %s, which %s does not define", handler, handlersRel)})
			}
		}
		if field, ok := yString(m["catalog_field"]); ok {
			if !strings.HasSuffix(field, "_key") {
				out = append(out, finding{rid, where, fmt.Sprintf("catalog_field %s does not end in _key", field)})
			}
			if other, dup := fields[field]; dup {
				out = append(out, finding{rid, where, fmt.Sprintf("shares catalog_field %s with %s", field, other)})
			}
			fields[field] = where
		}
		if r, ok := yString(m["retention"]); ok && !contains(retentionClasses, r) {
			out = append(out, finding{rid, where, fmt.Sprintf("has unknown retention class %q", r)})
		}
		applies, ok := m["applies_to"].([]any)
		bad := !ok || len(applies) == 0
		for _, a := range applies {
			if s, ok := a.(string); !ok || !contains(mediaTypes, s) {
				bad = true
			}
		}
		if bad {
			out = append(out, finding{rid, where, "applies_to is not a list of media types"})
		}
		if f, ok := yString(m["filename"]); !ok || strings.Contains(f, "/") {
			out = append(out, finding{rid, where, "has no filename"})
		}
	}
	var names []string
	for name := range functions {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		if strings.HasPrefix(name, "render_") && !used[name] {
			out = append(out, finding{rid, handlersRel, fmt.Sprintf("handler %s renders a kind that has no profile", name)})
		}
	}
	searched := yStrings(yGet(v.cfg, "retired_kind_search"))
	for _, kind := range retired {
		if kinds[kind] {
			out = append(out, finding{rid, "profiles/" + kind + ".yaml", kind + " is retired but still has a profile"})
		}
		word := regexp.MustCompile(`(^|[^A-Za-z0-9])` + regexp.QuoteMeta(kind) + `([^A-Za-z0-9]|$)`)
		for _, dir := range searched {
			var paths []string
			filepath.Walk(filepath.Join(v.root, dir), func(p string, info os.FileInfo, err error) error {
				if err == nil && !info.IsDir() && !strings.Contains(p, "__pycache__") && !strings.HasSuffix(p, ".pyc") {
					paths = append(paths, p)
				}
				return nil
			})
			sort.Strings(paths)
			for _, p := range paths {
				data, err := os.ReadFile(p)
				if err != nil || !utf8ish(data) {
					continue
				}
				rel, _ := filepath.Rel(v.root, p)
				for n, line := range strings.Split(string(data), "\n") {
					if word.MatchString(line) {
						out = append(out, finding{rid, at(filepath.ToSlash(rel), n+1), "mentions " + kind + ", which is retired"})
						break
					}
				}
			}
		}
	}
	return out
}

func utf8ish(data []byte) bool { return !bytes.Contains(data, []byte{0}) }

// --- H2 ----------------------------------------------------------------------------------------

var keyish = regexp.MustCompile(`(?i)(key|prefix)`)

// keyRoot: "tenants/" that does not follow "/" or a word character (a URL path is not a key).
func keyRoot(s string) bool {
	for i := 0; ; {
		j := strings.Index(s[i:], "tenants/")
		if j < 0 {
			return false
		}
		k := i + j
		if k == 0 {
			return true
		}
		c := s[k-1]
		if !(c == '/' || c == '_' || c >= '0' && c <= '9' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z') {
			return true
		}
		i = k + 1
	}
}

// fparts splits an f-string's text into its literal parts and its expressions.
func fparts(s string) ([]string, []string) {
	var lits, exprs []string
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c == '{' && i+1 < len(s) && s[i+1] == '{' {
			b.WriteByte('{')
			i++
			continue
		}
		if c == '}' && i+1 < len(s) && s[i+1] == '}' {
			b.WriteByte('}')
			i++
			continue
		}
		if c == '{' {
			lits = append(lits, b.String())
			b.Reset()
			level, j := 1, i+1
			for j < len(s) && level > 0 {
				if s[j] == '{' {
					level++
				} else if s[j] == '}' {
					level--
				}
				j++
			}
			exprs = append(exprs, s[i+1:j-1])
			i = j - 1
			continue
		}
		b.WriteByte(c)
	}
	lits = append(lits, b.String())
	return lits, exprs
}

func spanText(toks []token, span [2]int) string {
	var parts []string
	for i := span[0]; i <= span[1] && i < len(toks); i++ {
		parts = append(parts, toks[i].text)
	}
	return strings.Join(parts, " ")
}

func checkKeys(v *repoView) []finding {
	const rid = "H2-keys"
	keysModule := v.setting("keys_module")
	var out []finding
	for _, f := range v.py {
		if f.rel == keysModule {
			continue
		}
		docs := docstrings(f.toks)
		flagged := map[int]bool{}
		for i, t := range f.toks {
			if t.kind != tString || docs[i] || flagged[t.line] {
				continue
			}
			if t.fstr {
				lits, exprs := fparts(t.text)
				if keyRoot(strings.Join(lits, "\x00")) {
					flagged[t.line] = true
					out = append(out, finding{rid, at(f.rel, t.line), "spells out an object key"})
					continue
				}
				slash := false
				for _, l := range lits {
					slash = slash || strings.Contains(l, "/")
				}
				dyn := false
				for _, e := range exprs {
					dyn = dyn || keyish.MatchString(e)
				}
				if slash && dyn {
					flagged[t.line] = true
					out = append(out, finding{rid, at(f.rel, t.line), "assembles an object key from parts"})
				}
				continue
			}
			if keyRoot(t.text) {
				flagged[t.line] = true
				out = append(out, finding{rid, at(f.rel, t.line), "spells out an object key"})
				continue
			}
			// a literal with "/" joined with `+` to something named like a key or a prefix
			if strings.Contains(t.text, "/") {
				for _, side := range []int{i - 1, i + 1} {
					if side < 0 || side >= len(f.toks) || !isOp(f.toks[side], "+") {
						continue
					}
					var other [2]int
					if side < i {
						other = leftOperand(f.toks, side)
					} else {
						other = rightOperand(f.toks, side)
					}
					if keyish.MatchString(spanText(f.toks, other)) {
						flagged[t.line] = true
						out = append(out, finding{rid, at(f.rel, t.line), "assembles an object key from parts"})
						break
					}
				}
			}
		}
	}
	return out
}

// --- H3 ----------------------------------------------------------------------------------------

var catalogWrites = []string{"put_item", "update_item", "delete_item", "batch_write_item", "transact_write_items",
	"execute_statement", "batch_execute_statement", "execute_transaction", "batch_writer"}
var stateWord = regexp.MustCompile(`(^|[^A-Za-z0-9_])#?state([^A-Za-z0-9_]|$)`)

func writeCalls(toks []token, from, to int) []int {
	var out []int
	for i := from; i < to && i < len(toks); i++ {
		if isOp(toks[i], "(") && i >= 2 && isOp(toks[i-2], ".") && toks[i-1].kind == tName && contains(catalogWrites, toks[i-1].text) {
			out = append(out, i-1)
		}
	}
	return out
}

func assignedStrings(toks []token, name string) ([]string, int, bool) {
	for i := 0; i+2 < len(toks); i++ {
		if toks[i].kind == tName && toks[i].text == name && toks[i].depth == 0 && (i == 0 || toks[i-1].kind == tNewline) {
			j := i + 1
			if isOp(toks[j], ":") { // annotated: NAME: type = value
				for j < len(toks) && !isOp(toks[j], "=") && toks[j].kind != tNewline {
					j++
				}
			}
			if j >= len(toks) || !isOp(toks[j], "=") {
				continue
			}
			var vals []string
			for k := j + 1; k < len(toks) && toks[k].kind != tNewline; k++ {
				if toks[k].kind == tString {
					vals = append(vals, toks[k].text)
				}
			}
			return vals, toks[i].line, true
		}
	}
	return nil, 0, false
}

type pyFunc struct {
	name       string
	start, end int // token span of the def, to the next def or class at any depth
	line       int
}

func functions(toks []token) []pyFunc {
	var out []pyFunc
	for i, t := range toks {
		if isName(t, "def") && i+1 < len(toks) && toks[i+1].kind == tName {
			out = append(out, pyFunc{name: toks[i+1].text, start: i, line: t.line})
		}
	}
	for i := range out {
		end := len(toks)
		for j := out[i].start + 1; j < len(toks); j++ {
			if isName(toks[j], "def", "class") && (j == 0 || toks[j-1].kind == tNewline) {
				end = j
				break
			}
		}
		out[i].end = end
	}
	return out
}

func checkTransitions(v *repoView) []finding {
	const rid = "H3-transitions"
	assetsModule := v.setting("assets_module")
	var out []finding
	var states []string
	var assetsFile *pyFile
	for i := range v.py {
		if v.py[i].rel == assetsModule {
			assetsFile = &v.py[i]
		}
	}
	if assetsFile != nil {
		states, _, _ = assignedStrings(assetsFile.toks, "STATES")
	}
	if len(states) == 0 {
		out = append(out, finding{rid, assetsModule, "does not declare STATES"})
	}
	for _, f := range v.py {
		docs := docstrings(f.toks)
		if !strings.HasPrefix(f.rel, "common/") {
			for _, i := range writeCalls(f.toks, 0, len(f.toks)) {
				out = append(out, finding{rid, at(f.rel, f.toks[i].line), fmt.Sprintf("calls %s: catalog writes belong in common/", f.toks[i].text)})
			}
		} else {
			for _, fn := range functions(f.toks) {
				if len(writeCalls(f.toks, fn.start, fn.end)) == 0 {
					continue
				}
				writesState := false
				for k := fn.start; k < fn.end; k++ {
					if f.toks[k].kind == tString && !docs[k] && stateWord.MatchString(f.toks[k].text) {
						writesState = true
					}
				}
				if writesState && !(f.rel == assetsModule && (fn.name == "transition" || fn.name == "create")) {
					out = append(out, finding{rid, at(f.rel, fn.line), fn.name + "() writes an asset's state outside transition()"})
				}
			}
		}
		for i, t := range f.toks {
			if t.kind == tName && t.text == "transition" && i+1 < len(f.toks) && isOp(f.toks[i+1], "(") &&
				!(i > 0 && isName(f.toks[i-1], "def")) {
				close := matching(f.toks, i+1)
				spans := args(f.toks, i+1, close)
				if len(spans) >= 2 {
					if s, ok := singleString(f.toks, spans[1]); ok && len(states) > 0 && !contains(states, s) {
						out = append(out, finding{rid, at(f.rel, t.line), fmt.Sprintf("moves an asset to %q, which is not a declared state", s)})
					}
				}
			}
		}
	}
	if assetsFile != nil {
		var transition *pyFunc
		for _, fn := range functions(assetsFile.toks) {
			if fn.name == "transition" {
				fn := fn
				transition = &fn
			}
		}
		source := ""
		if transition != nil {
			source = spanText(assetsFile.toks, [2]int{transition.start, transition.end - 1})
		}
		if !strings.Contains(source, "ConditionExpression") || !strings.Contains(source, "version") {
			out = append(out, finding{rid, assetsModule, "transition() does not write with a condition on version"})
		}
		if names, line, ok := assignedStrings(assetsFile.toks, "TRANSITIONS"); ok {
			for _, s := range names {
				if len(states) > 0 && !contains(states, s) {
					out = append(out, finding{rid, at(assetsModule, line), fmt.Sprintf("TRANSITIONS names %q, which is not a declared state", s)})
				}
			}
		}
	}
	return out
}

// --- H4 ----------------------------------------------------------------------------------------

var etag = regexp.MustCompile(`(?i)e[-_]?tag`)

func checkETags(v *repoView) []finding {
	const rid = "H4-content-identity"
	allowed := yStrings(yGet(v.cfg, "etag_allowed"))
	var out []finding
	for _, f := range v.py {
		if contains(allowed, f.rel) {
			continue
		}
		for n, line := range strings.Split(f.text, "\n") {
			if etag.MatchString(line) {
				out = append(out, finding{rid, at(f.rel, n+1), "uses the storage ETag"})
			}
		}
	}
	return out
}

// --- H5 ----------------------------------------------------------------------------------------

func resultNames(m any) map[string]bool {
	out := map[string]bool{}
	mm, ok := m.(map[string]any)
	if !ok {
		out["?"] = true
		return out
	}
	for k := range mm {
		out[strings.TrimSuffix(k, ".$")] = true
	}
	return out
}

func onlyKindStatus(names map[string]bool) ([]string, bool) {
	var extra []string
	for n := range names {
		if n != "kind" && n != "status" {
			extra = append(extra, n)
		}
	}
	sort.Strings(extra)
	return extra, len(extra) == 0
}

func walkStates(states map[string]any, where string, inMap bool, out *[]finding) {
	var names []string
	for name := range states {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		state, _ := states[name].(map[string]any)
		here := where + "#" + name
		switch state["Type"] {
		case "Task":
			rp, hasRP := state["ResultPath"]
			drops := hasRP && rp == nil
			selector, hasSel := state["ResultSelector"]
			if !drops && !hasSel {
				*out = append(*out, finding{"H5-pointers", here, "keeps the whole task result"})
			} else if !drops {
				if extra, ok := onlyKindStatus(resultNames(selector)); !ok {
					*out = append(*out, finding{"H5-pointers", here, fmt.Sprintf("keeps %v of the task result", extra)})
				}
			}
		case "Pass":
			if inMap {
				produced := map[string]bool{}
				given := false
				for _, key := range []string{"Parameters", "Result"} {
					if value, ok := state[key]; ok {
						given = true
						for n := range resultNames(value) {
							produced[n] = true
						}
					}
				}
				if !given {
					produced["?"] = true
				}
				if _, ok := onlyKindStatus(produced); !ok {
					*out = append(*out, finding{"H5-pointers", here, "passes on more than kind and status"})
				}
			}
		case "Map":
			inner, _ := state["ItemProcessor"].(map[string]any)
			if inner == nil {
				inner, _ = state["Iterator"].(map[string]any)
			}
			sub, _ := inner["States"].(map[string]any)
			walkStates(sub, here, true, out)
		case "Parallel":
			branches, _ := state["Branches"].([]any)
			for _, b := range branches {
				bm, _ := b.(map[string]any)
				sub, _ := bm["States"].(map[string]any)
				walkStates(sub, here, inMap, out)
			}
		}
	}
}

func checkPointers(v *repoView) []finding {
	var out []finding
	files, _ := filepath.Glob(filepath.Join(v.root, "statemachines", "*.json"))
	sort.Strings(files)
	for _, p := range files {
		where := "statemachines/" + filepath.Base(p)
		data, _ := os.ReadFile(p)
		var def map[string]any
		if err := json.Unmarshal(data, &def); err != nil {
			out = append(out, finding{"H5-pointers", where, "is not valid JSON"})
			continue
		}
		states, _ := def["States"].(map[string]any)
		walkStates(states, where, false, &out)
	}
	return out
}

// --- H6 ----------------------------------------------------------------------------------------

func asList(v any) []any {
	switch x := v.(type) {
	case []any:
		return x
	case nil:
		return nil
	default:
		return []any{x}
	}
}

func globMatch(pattern, value string) bool {
	ok, _ := path.Match(strings.ToLower(pattern), strings.ToLower(value))
	if ok {
		return true
	}
	// path.Match does not let * cross "/"; resources and actions use * across it
	re := "^" + strings.ReplaceAll(regexp.QuoteMeta(strings.ToLower(pattern)), `\*`, ".*") + "$"
	matched, _ := regexp.MatchString(re, strings.ToLower(value))
	return matched
}

func allows(statement map[string]any, action string) bool {
	for _, a := range asList(statement["Action"]) {
		if s, ok := a.(string); ok && globMatch(s, action) {
			return true
		}
	}
	return false
}

func covers(statement map[string]any, bucket string) bool {
	probe := "arn:aws:s3:::" + bucket + "/tenants/x"
	for _, r := range asList(statement["Resource"]) {
		if s, ok := r.(string); ok && (globMatch(s, probe) || s == "arn:aws:s3:::"+bucket) {
			return true
		}
	}
	return false
}

func checkKeyGrants(v *repoView) []finding {
	const rid = "H6-key-grants"
	data, err := os.ReadFile(filepath.Join(v.root, "deploy", "buckets.yaml"))
	if err != nil {
		return []finding{{rid, "deploy/buckets.yaml", "cannot be read"}}
	}
	doc, err := yamlLoad(string(data))
	if err != nil {
		return []finding{{rid, "deploy/buckets.yaml", "cannot be read"}}
	}
	encrypted := map[string]string{}
	if m, ok := doc.(ymap); ok {
		for name, settings := range m {
			if alias, ok := yString(yGet(settings, "encryption")); ok && alias != "" {
				encrypted[name] = alias
			}
		}
	}
	var buckets []string
	for b := range encrypted {
		buckets = append(buckets, b)
	}
	sort.Strings(buckets)
	var out []finding
	files, _ := filepath.Glob(filepath.Join(v.root, "iam", "*.json"))
	sort.Strings(files)
	needs := map[string]string{"read": "kms:Decrypt", "write": "kms:GenerateDataKey"}
	modes := []struct{ name, action string }{{"read", "s3:GetObject"}, {"write", "s3:PutObject"}}
	for _, p := range files {
		where := "iam/" + filepath.Base(p)
		raw, _ := os.ReadFile(p)
		var policy map[string]any
		if err := json.Unmarshal(raw, &policy); err != nil {
			out = append(out, finding{rid, where, "is not a policy document"})
			continue
		}
		var statements []map[string]any
		for _, s := range asList(policy["Statement"]) {
			if m, ok := s.(map[string]any); ok && m["Effect"] == "Allow" {
				statements = append(statements, m)
			}
		}
		for _, bucket := range buckets {
			alias := encrypted[bucket]
			for _, mode := range modes {
				touches := false
				for _, s := range statements {
					if covers(s, bucket) && allows(s, mode.action) {
						touches = true
					}
				}
				if !touches {
					continue
				}
				granted := false
				for _, s := range statements {
					cond, _ := json.Marshal(s["Condition"])
					if allows(s, needs[mode.name]) && strings.Contains(string(cond), alias) {
						granted = true
					}
				}
				if !granted {
					out = append(out, finding{rid, where, fmt.Sprintf("may %s objects in %s without %s under %s", mode.name, bucket, needs[mode.name], alias)})
				}
			}
		}
	}
	return out
}

// --- H7 ----------------------------------------------------------------------------------------

var stepName = regexp.MustCompile(`^(\d{4})_[a-z0-9_]+\.py$`)

func checkReleaseSteps(v *repoView) []finding {
	const rid = "H7-release-steps"
	dir := v.setting("release_steps")
	entries, _ := os.ReadDir(filepath.Join(v.root, dir))
	var out []finding
	seen := map[string]string{}
	for _, e := range entries {
		name := e.Name()
		if e.IsDir() || !strings.HasSuffix(name, ".py") || name == "handler.py" || strings.HasPrefix(name, "_") {
			continue
		}
		where := path.Join(dir, name)
		m := stepName.FindStringSubmatch(name)
		if m == nil {
			out = append(out, finding{rid, where, "is not named NNNN_<name>.py"})
			continue
		}
		if other, dup := seen[m[1]]; dup {
			out = append(out, finding{rid, where, "shares its number with " + other})
		}
		seen[m[1]] = name
		data, _ := os.ReadFile(filepath.Join(v.root, dir, name))
		toks := tokenize(string(data))
		hasDoc := len(toks) > 0 && toks[0].kind == tString && strings.TrimSpace(toks[0].text) != ""
		if !hasDoc {
			out = append(out, finding{rid, where, "has no one-line description (module docstring)"})
		}
		if !regexp.MustCompile(`(?m)^def run\(`).Match(data) {
			out = append(out, finding{rid, where, "has no function run()"})
		}
	}
	return out
}
