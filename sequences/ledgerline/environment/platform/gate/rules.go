package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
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
	{"H1-posting-rules", "every posting rule is well formed and every transaction type the code names has one (docs/adr/0001)", checkPostingRules},
	{"H2-money", "outside the money module, no float arithmetic on amounts and no scaling by a literal 100 or 0.01 (docs/adr/0002)", checkMoney},
	{"H4-event-catalog", "every published detail-type is catalogued with frozen schemas; only the publisher sends events (docs/adr/0004)", checkEvents},
	{"H5-append-only", "only registered writer roles may write the ledger and none may delete from it (docs/adr/0005)", checkWriters},
	{"H6-ledger-write", "only the ledger write helper writes ledger_entries (docs/adr/0006)", checkLedgerWrite},
}

type pyFile struct {
	rel  string
	toks []token
}

type repoView struct {
	root   string
	config any
	files  []pyFile
	cfgErr error
}

func loadRepo(root string) *repoView {
	v := &repoView{root: root}
	text, err := os.ReadFile(filepath.Join(root, "gate", "config.yaml"))
	if err == nil {
		v.config, err = yamlLoad(string(text))
	}
	v.cfgErr = err
	for _, codeRoot := range yStrings(yGet(v.config, "code_roots")) {
		base := filepath.Join(root, codeRoot)
		var paths []string
		filepath.Walk(base, func(p string, info os.FileInfo, err error) error {
			if err != nil || info.IsDir() {
				if info != nil && info.IsDir() && (info.Name() == "__pycache__" || strings.HasPrefix(info.Name(), ".")) {
					return filepath.SkipDir
				}
				return nil
			}
			dir := filepath.Base(filepath.Dir(p))
			if strings.HasSuffix(p, ".py") || (dir == "bin" && filepath.Ext(p) == "") {
				paths = append(paths, p)
			}
			return nil
		})
		sort.Strings(paths)
		for _, p := range paths {
			data, err := os.ReadFile(p)
			if err != nil {
				continue
			}
			rel, _ := filepath.Rel(root, p)
			v.files = append(v.files, pyFile{filepath.ToSlash(rel), tokenize(string(data))})
		}
	}
	return v
}

func (v *repoView) setting(path ...string) string {
	s, _ := yString(yGet(v.config, path...))
	return s
}

func readYAML(root, rel string) (any, error) {
	text, err := os.ReadFile(filepath.Join(root, rel))
	if err != nil {
		return nil, err
	}
	return yamlLoad(string(text))
}

func at(rel string, line int) string { return fmt.Sprintf("%s:%d", rel, line) }

// --- H1 posting rules ---------------------------------------------------------------------------

var coreAttributes = map[string]bool{"account_id": true, "seq": true, "entry_id": true, "txn_ref": true, "txn_type": true,
	"side": true, "amount": true, "posted_at": true}
var termRe = regexp.MustCompile(`^\s*([+-]?)\s*([A-Za-z_][A-Za-z0-9_]*)`)

func amountTerms(expression string) map[string]int {
	out := map[string]int{}
	text := strings.TrimSpace(expression)
	position := 0
	for position < len(text) {
		m := termRe.FindStringSubmatchIndex(text[position:])
		if m == nil {
			return nil
		}
		sign := text[position+m[2] : position+m[3]]
		if position > 0 && sign == "" {
			return nil
		}
		name := text[position+m[4] : position+m[5]]
		if sign == "-" {
			out[name]--
		} else {
			out[name]++
		}
		position += m[1]
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

const postingRegistry = "contracts/posting_rules.yaml"

func checkPostingRules(v *repoView) []finding {
	const id = "H1-posting-rules"
	registry, err := readYAML(v.root, postingRegistry)
	if err != nil {
		return []finding{{id, postingRegistry, fmt.Sprintf("cannot be read: %v", err)}}
	}
	var out []finding
	roles, rolesOK := yGet(registry, "roles").(ymap)
	rules, rulesOK := yGet(registry, "rules").(ymap)
	if !rolesOK || !rulesOK || len(rules) == 0 {
		return []finding{{id, postingRegistry, "must define roles and at least one rule"}}
	}
	names := make([]string, 0, len(rules))
	for name := range rules {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		where := postingRegistry + "#" + name
		def, ok := rules[name].(ymap)
		if !ok || (def["legs"] == nil && def["amends"] == nil) {
			out = append(out, finding{id, where, "rule has neither legs nor amends"})
			continue
		}
		if amends, present := def["amends"]; present && amends != nil {
			var listed []string
			if m, ok := amends.(ymap); ok {
				listed = append(yStrings(m["set"]), yStrings(m["remove"])...)
			}
			if len(listed) == 0 {
				out = append(out, finding{id, where, "amends lists no attribute to set or remove"})
			}
			sort.Strings(listed)
			for _, attribute := range listed {
				if coreAttributes[attribute] {
					out = append(out, finding{id, where, fmt.Sprintf("amends names the core entry attribute '%s'", attribute)})
				}
			}
		}
		legs, present := def["legs"]
		if !present || legs == nil {
			continue
		}
		list, isList := legs.([]any)
		broken := !isList || len(list) < 2
		totals := map[string]int{}
		reported := false
		for _, item := range list {
			leg, ok := item.(ymap)
			role, _ := yString(leg["role"])
			side, _ := yString(leg["side"])
			if _, known := roles[role]; !ok || !known || (side != "debit" && side != "credit") {
				out = append(out, finding{id, where, fmt.Sprintf("leg %v needs a known role and a side of debit or credit", item)})
				broken, reported = true, true
				continue
			}
			expression := fmt.Sprint(leg["amount"])
			terms := amountTerms(expression)
			if terms == nil {
				out = append(out, finding{id, where, fmt.Sprintf("cannot read amount expression '%s'", expression)})
				broken, reported = true, true
				continue
			}
			sign := 1
			if side == "credit" {
				sign = -1
			}
			for term, factor := range terms {
				totals[term] += sign * factor
			}
		}
		if broken && !reported {
			out = append(out, finding{id, where, "a rule with legs needs at least two"})
		}
		var unbalanced []string
		for term, value := range totals {
			if value != 0 {
				unbalanced = append(unbalanced, term)
			}
		}
		sort.Strings(unbalanced)
		if len(unbalanced) > 0 && !broken {
			out = append(out, finding{id, where, "legs do not balance: debit and credit differ in " + strings.Join(unbalanced, ", ")})
		}
	}
	for _, f := range v.files {
		seen := map[string]bool{}
		for _, ref := range referencedTypes(f.toks) {
			key := fmt.Sprintf("%d %s", ref.line, ref.value)
			if seen[key] {
				continue
			}
			seen[key] = true
			if _, known := rules[ref.value]; !known {
				out = append(out, finding{id, at(f.rel, ref.line), fmt.Sprintf("refers to transaction type '%s', which has no posting rule", ref.value)})
			}
		}
	}
	return out
}

type literalRef struct {
	line  int
	value string
}

var compareOps = map[string]bool{"==": true, "!=": true}

func referencedTypes(toks []token) []literalRef {
	var out []literalRef
	txnWord := map[string]bool{"txn": false}
	_ = txnWord
	mentionsTxnType := func(span [2]int) bool {
		for _, id := range identifiers(toks, span) {
			if id == "txn_type" || strings.Contains(id, "txn_type") {
				return true
			}
		}
		return false
	}
	for i, t := range toks {
		// calls: posting_rules.legs("x"), posting_rules.rule("x"), ledger_write.amend("x"); keyword txn_type="x"
		if isOp(t, "(") {
			name := callName(toks, i)
			closeAt := matching(toks, i)
			parts := args(toks, i, closeAt)
			if (name == "posting_rules.legs" || name == "posting_rules.rule" || name == "ledger_write.amend") && len(parts) > 0 {
				if s, ok := singleString(toks, parts[0]); ok {
					out = append(out, literalRef{t.line, s})
				}
			}
			if name != "" && !isName(toks[i-1], "dict") || name == "dict" {
				for _, part := range parts {
					if part[1]-part[0] >= 3 && isName(toks[part[0]], "txn_type") && isOp(toks[part[0]+1], "=") {
						if s, ok := singleString(toks, [2]int{part[0] + 2, part[1]}); ok {
							out = append(out, literalRef{toks[part[0]].line, s})
						}
					}
				}
			}
		}
		// comparisons
		if t.kind == tOp && compareOps[t.text] || isName(t, "in") && i > 0 && !isName(toks[i-1], "for") {
			opStart := i
			if isName(t, "in") && i > 0 && isName(toks[i-1], "not") {
				opStart = i - 1
			}
			if isName(t, "in") && isForTarget(toks, i) {
				continue
			}
			left := [2]int{atomStart(toks, opStart), opStart}
			right := [2]int{i + 1, atomEnd(toks, i+1)}
			if mentionsTxnType(left) || mentionsTxnType(right) {
				for _, side := range [][2]int{left, right} {
					if s, ok := singleString(toks, side); ok {
						out = append(out, literalRef{t.line, s})
					} else if items, ok := stringElements(toks, side); ok && side[1] > side[0] && isOp(toks[side[0]], "(", "[", "{") {
						for _, s := range items {
							out = append(out, literalRef{t.line, s})
						}
					}
				}
			}
		}
		// NAME_TXN_TYPES = (...), HANDLERS = {...}
		if t.kind == tName && (strings.HasSuffix(t.text, "TXN_TYPES") || strings.HasSuffix(t.text, "HANDLERS")) && t.depth == 0 &&
			(i == 0 || toks[i-1].kind == tNewline) {
			j := i + 1
			if j < len(toks) && isOp(toks[j], ":") {
				for j < len(toks) && !isOp(toks[j], "=") && toks[j].kind != tNewline {
					j++
				}
			}
			if j < len(toks) && isOp(toks[j], "=") && j+1 < len(toks) {
				end := j + 1
				for end < len(toks) && toks[end].kind != tNewline {
					end++
				}
				if items, ok := stringElements(toks, [2]int{j + 1, end}); ok {
					for _, s := range items {
						out = append(out, literalRef{t.line, s})
					}
				}
			}
		}
		// {"txn_type": "x"}
		if t.kind == tString && !t.fstr && t.text == "txn_type" && i+2 < len(toks) && isOp(toks[i+1], ":") && toks[i+2].kind == tString &&
			!toks[i+2].fstr && i > 0 && isOp(toks[i-1], "{", ",") && i+3 < len(toks) && isOp(toks[i+3], ",", "}") {
			out = append(out, literalRef{toks[i+2].line, toks[i+2].text})
		}
	}
	return out
}

// isForTarget: the "in" at i belongs to a for clause (for x in ...).
func isForTarget(toks []token, i int) bool {
	for j := i - 1; j >= 0 && toks[j].kind != tNewline; j-- {
		if isOp(toks[j], "(", "[", "{", ")", "]", "}") && toks[j].depth < toks[i].depth {
			return false
		}
		if isName(toks[j], "for") && toks[j].depth == toks[i].depth {
			return true
		}
		if isOp(toks[j], ",", "=", ":") && toks[j].depth == toks[i].depth || isName(toks[j], "if", "and", "or", "return", "not") {
			return false
		}
	}
	return false
}

// --- H2 money -------------------------------------------------------------------------------------

func isScale(toks []token, span [2]int) bool {
	if span[1]-span[0] == 1 && toks[span[0]].kind == tNumber {
		text := strings.ToLower(toks[span[0]].text)
		f, err := strconv.ParseFloat(strings.ReplaceAll(text, "_", ""), 64)
		return err == nil && (f == 100 || f == 0.01)
	}
	if span[1]-span[0] >= 4 && (isName(toks[span[0]], "Decimal") || (span[1]-span[0] >= 6 && isName(toks[span[0]], "decimal") && isOp(toks[span[0]+1], ".") && isName(toks[span[0]+2], "Decimal"))) {
		open := span[0] + 1
		if isName(toks[span[0]], "decimal") {
			open = span[0] + 3
		}
		if isOp(toks[open], "(") && matching(toks, open) == span[1]-1 {
			parts := args(toks, open, span[1]-1)
			if len(parts) > 0 {
				if s, ok := singleString(toks, parts[0]); ok {
					switch s {
					case "100", "100.0", "0.01", ".01":
						return true
					}
				}
				return isScale(toks, parts[0])
			}
		}
	}
	return false
}

func isFloatLiteral(toks []token, span [2]int, floatNames map[string]bool) bool {
	if span[1]-span[0] != 1 {
		return false
	}
	t := toks[span[0]]
	if t.kind == tNumber {
		text := strings.ToLower(t.text)
		return !strings.HasPrefix(text, "0x") && (strings.Contains(text, ".") || strings.Contains(text, "e")) && !strings.HasSuffix(text, "j")
	}
	return t.kind == tName && floatNames[t.text]
}

func checkMoney(v *repoView) []finding {
	const id = "H2-money"
	module := v.setting("money", "module")
	words := map[string]bool{}
	for _, w := range yStrings(yGet(v.config, "money", "amount_names")) {
		words[strings.ToLower(w)] = true
	}
	var out []finding
	for _, f := range v.files {
		if f.rel == module {
			continue
		}
		toks := f.toks
		floatNames := map[string]bool{}
		for i, t := range toks {
			if t.kind == tName && i+2 < len(toks) && isOp(toks[i+1], "=") && toks[i+2].kind == tNumber &&
				(i == 0 || toks[i-1].kind == tNewline) && (i+3 >= len(toks) || toks[i+3].kind == tNewline) &&
				isFloatLiteral(toks, [2]int{i + 2, i + 3}, nil) {
				floatNames[t.text] = true
			}
		}
		seen := map[string]bool{}
		report := func(line int, what string) {
			key := fmt.Sprintf("%d %s", line, what)
			if !seen[key] {
				seen[key] = true
				out = append(out, finding{id, at(f.rel, line), what})
			}
		}
		for i, t := range toks {
			if t.kind == tOp && (mulOps[t.text] || addOps[t.text]) && isBinary(toks, i) {
				left, right := leftOperand(toks, i), rightOperand(toks, i)
				scaleOp := mulOps[t.text] && t.text != "@"
				for _, pair := range [][2][2]int{{left, right}, {right, left}} {
					literal, other := pair[0], pair[1]
					if !mentions(toks, other, words) {
						continue
					}
					if isScale(toks, literal) && scaleOp {
						report(t.line, "scales an amount by a literal 100 or 0.01")
					} else if isFloatLiteral(toks, literal, floatNames) {
						report(t.line, "float arithmetic on an amount")
					}
				}
				if t.text == "/" && (mentions(toks, left, words) || mentions(toks, right, words)) && !isScale(toks, left) && !isScale(toks, right) {
					report(t.line, "true division on an amount (the result is a float)")
				}
			}
			if isOp(t, "(") && i > 0 && isName(toks[i-1], "float") && (i < 2 || !isOp(toks[i-2], ".")) {
				parts := args(toks, i, matching(toks, i))
				if len(parts) > 0 && mentions(toks, parts[0], words) {
					report(t.line, "converts an amount to float")
				}
			}
		}
	}
	return out
}

// --- H4 event catalog --------------------------------------------------------------------------------

var eventCalls = map[string]bool{"events.publish": true, "events.build": true, "events.parse": true,
	"events.current_version": true, "events.schema_for": true}
var schemaFile = regexp.MustCompile(`^v(\d+)\.json$`)

func checkEvents(v *repoView) []finding {
	const id = "H4-event-catalog"
	catalogPath := v.setting("events", "catalog")
	publisher := v.setting("events", "publisher")
	var out []finding
	known := map[string]bool{}
	doc, err := readYAML(v.root, catalogPath)
	if err != nil {
		out = append(out, finding{id, catalogPath, fmt.Sprintf("cannot be read: %v", err)})
	} else {
		catalog, _ := yGet(doc, "events").(ymap)
		rootRel := path.Dir(catalogPath)
		root := filepath.Join(v.root, filepath.FromSlash(rootRel))
		entries, _ := os.ReadDir(root)
		var onDisk []string
		for _, e := range entries {
			if e.IsDir() {
				onDisk = append(onDisk, e.Name())
			}
		}
		sort.Strings(onDisk)
		for _, dir := range onDisk {
			if _, ok := catalog[dir]; !ok {
				out = append(out, finding{id, rootRel + "/" + dir, "has schemas but no entry in the catalog"})
			}
		}
		var types []string
		for name := range catalog {
			types = append(types, name)
			known[name] = true
		}
		sort.Strings(types)
		for _, detailType := range types {
			where := catalogPath + "#" + detailType
			entry, _ := catalog[detailType].(ymap)
			versions, _ := yGet(entry, "versions").(ymap)
			var numbers []int
			valid := len(versions) > 0
			for key := range versions {
				n, err := strconv.Atoi(key)
				if err != nil {
					valid = false
					continue
				}
				numbers = append(numbers, n)
			}
			sort.Ints(numbers)
			for index, n := range numbers {
				if n != index+1 {
					valid = false
				}
			}
			if !valid {
				out = append(out, finding{id, where, "versions must be numbered 1, 2, ... without gaps"})
				continue
			}
			newest := numbers[len(numbers)-1]
			if current, ok := entry["current"].(int64); !ok || int(current) != newest {
				out = append(out, finding{id, where, fmt.Sprintf("current is %v but the newest version is %d", entry["current"], newest)})
			}
			dir := filepath.Join(root, detailType)
			files := map[int]string{}
			if listed, err := os.ReadDir(dir); err == nil {
				for _, e := range listed {
					if m := schemaFile.FindStringSubmatch(e.Name()); m != nil {
						n, _ := strconv.Atoi(m[1])
						files[n] = e.Name()
					}
				}
			}
			var extra []int
			for n := range files {
				if _, ok := versions[strconv.Itoa(n)]; !ok {
					extra = append(extra, n)
				}
			}
			sort.Ints(extra)
			for _, n := range extra {
				out = append(out, finding{id, fmt.Sprintf("%s/%s/%s", rootRel, detailType, files[n]), "schema file is not listed in the catalog"})
			}
			for _, n := range numbers {
				rel := fmt.Sprintf("%s/%s/v%d.json", rootRel, detailType, n)
				name, ok := files[n]
				if !ok {
					out = append(out, finding{id, rel, "listed in the catalog but the schema file does not exist"})
					continue
				}
				data, _ := os.ReadFile(filepath.Join(dir, name))
				var parsed any
				if err := json.Unmarshal(data, &parsed); err != nil {
					out = append(out, finding{id, rel, fmt.Sprintf("is not a JSON Schema document: %v", err)})
				} else if _, isObject := parsed.(map[string]any); !isObject {
					out = append(out, finding{id, rel, "is not a JSON Schema document: not a JSON object"})
				}
				sum := sha256.Sum256(data)
				recorded, _ := yString(yGet(versions[strconv.Itoa(n)], "sha256"))
				if recorded != hex.EncodeToString(sum[:]) {
					out = append(out, finding{id, rel, "differs from the SHA-256 the catalog records for this published version"})
				}
			}
		}
	}
	for _, f := range v.files {
		toks := f.toks
		for i, t := range toks {
			if isOp(t, "(") {
				name := callName(toks, i)
				if eventCalls[name] {
					parts := args(toks, i, matching(toks, i))
					if len(parts) > 0 {
						if s, ok := singleString(toks, parts[0]); ok && !known[s] {
							out = append(out, finding{id, at(f.rel, t.line), fmt.Sprintf("uses detail-type '%s', which is not in the event catalog", s)})
						}
					}
				}
				if strings.HasSuffix(name, "put_events") && f.rel != publisher {
					out = append(out, finding{id, at(f.rel, t.line), "sends to EventBridge directly instead of through " + publisher})
				}
			}
			if t.kind == tString && !t.fstr && t.text == "DetailType" && i+2 < len(toks) && isOp(toks[i+1], ":") &&
				toks[i+2].kind == tString && !toks[i+2].fstr && !known[toks[i+2].text] && i+3 < len(toks) && isOp(toks[i+3], ",", "}") {
				out = append(out, finding{id, at(f.rel, t.line), fmt.Sprintf("uses detail-type '%s', which is not in the event catalog", toks[i+2].text)})
			}
		}
	}
	return out
}

// --- H5 registered writers ---------------------------------------------------------------------------

var writeActions = []string{"dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:BatchWriteItem", "dynamodb:PartiQLInsert", "dynamodb:PartiQLUpdate"}
var deleteActions = []string{"dynamodb:DeleteItem", "dynamodb:PartiQLDelete"}

func asList(v any) []any {
	switch x := v.(type) {
	case nil:
		return nil
	case []any:
		return x
	default:
		return []any{x}
	}
}

func wildMatch(pattern, value string) bool {
	matched, _ := path.Match(strings.ReplaceAll(strings.ReplaceAll(pattern, "[", "\\["), "]", "\\]"), value)
	if matched {
		return true
	}
	// path.Match's * does not cross "/"; IAM's does.
	re := "^" + strings.ReplaceAll(strings.ReplaceAll(regexp.QuoteMeta(pattern), `\*`, ".*"), `\?`, ".") + "$"
	ok, _ := regexp.MatchString(re, value)
	return ok
}

func allowedActions(policy map[string]any, actions []string, table string) []string {
	arn := "arn:aws:dynamodb:us-east-1:000000000000:table/" + table
	found := map[string]bool{}
	for _, raw := range asList(policy["Statement"]) {
		statement, ok := raw.(map[string]any)
		if !ok || statement["Effect"] != "Allow" {
			continue
		}
		resources := asList(statement["Resource"])
		if len(resources) == 0 {
			resources = []any{"*"}
		}
		match := false
		for _, r := range resources {
			if s, ok := r.(string); ok && (wildMatch(s, arn) || wildMatch(s, arn+"/index/x")) {
				match = true
			}
		}
		if !match {
			continue
		}
		for _, action := range actions {
			for _, a := range asList(statement["Action"]) {
				if s, ok := a.(string); ok && wildMatch(strings.ToLower(s), strings.ToLower(action)) {
					found[action] = true
				}
			}
		}
	}
	var out []string
	for a := range found {
		out = append(out, a)
	}
	sort.Strings(out)
	return out
}

func createdRoles(v *repoView) [][2]string {
	var out [][2]string
	for _, f := range v.files {
		if !strings.HasPrefix(f.rel, "deploy/components/") || !strings.HasSuffix(f.rel, ".py") || strings.Count(f.rel, "/") != 2 {
			continue
		}
		toks := f.toks
		constants := map[string]string{}
		for i, t := range toks {
			if t.kind == tName && t.depth == 0 && (i == 0 || toks[i-1].kind == tNewline) && i+3 < len(toks) &&
				isOp(toks[i+1], "=") && toks[i+2].kind == tString && !toks[i+2].fstr && toks[i+3].kind == tNewline {
				constants[t.text] = toks[i+2].text
			}
		}
		for i, t := range toks {
			if isOp(t, "(") && i > 0 && isName(toks[i-1], "ensure_role") {
				parts := args(toks, i, matching(toks, i))
				if len(parts) == 0 {
					continue
				}
				if s, ok := singleString(toks, parts[0]); ok {
					out = append(out, [2]string{s, f.rel})
				} else if parts[0][1]-parts[0][0] == 1 && toks[parts[0][0]].kind == tName {
					if s, ok := constants[toks[parts[0][0]].text]; ok {
						out = append(out, [2]string{s, f.rel})
					}
				}
			}
		}
	}
	return out
}

func checkWriters(v *repoView) []finding {
	const id = "H5-append-only"
	table := v.setting("ledger", "entries_table")
	writers := map[string]bool{}
	for _, w := range yStrings(yGet(v.config, "ledger", "writer_roles")) {
		writers[w] = true
	}
	exemptions := map[string]bool{}
	for _, raw := range asList(yGet(v.config, "ledger", "exemptions")) {
		if role, ok := yString(yGet(raw, "role")); ok {
			exemptions[role] = true
		}
	}
	var out []finding
	documents := map[string]map[string]any{}
	matches, _ := filepath.Glob(filepath.Join(v.root, "iam", "*.json"))
	sort.Strings(matches)
	var roles []string
	for _, p := range matches {
		rel := "iam/" + filepath.Base(p)
		role := strings.TrimSuffix(filepath.Base(p), ".json")
		data, _ := os.ReadFile(p)
		var doc map[string]any
		if err := json.Unmarshal(data, &doc); err != nil {
			out = append(out, finding{id, rel, fmt.Sprintf("is not a JSON policy document: %v", err)})
			continue
		}
		documents[role] = doc
		roles = append(roles, role)
	}
	for _, role := range roles {
		rel := "iam/" + role + ".json"
		if writes := allowedActions(documents[role], writeActions, table); len(writes) > 0 && !writers[role] && !exemptions[role] {
			out = append(out, finding{id, rel, fmt.Sprintf("allows %s on %s; %s is not a registered ledger writer", strings.Join(writes, ", "), table, role)})
		}
		if deletes := allowedActions(documents[role], deleteActions, table); len(deletes) > 0 {
			out = append(out, finding{id, rel, fmt.Sprintf("allows %s on %s; ledger entries are never deleted", strings.Join(deletes, ", "), table)})
		}
	}
	for _, pair := range createdRoles(v) {
		if _, ok := documents[pair[0]]; !ok {
			out = append(out, finding{id, pair[1], fmt.Sprintf("creates role %s, which has no policy document iam/%s.json", pair[0], pair[0])})
		}
	}
	var ex []string
	for role := range exemptions {
		ex = append(ex, role)
	}
	sort.Strings(ex)
	for _, role := range ex {
		if _, ok := documents[role]; !ok {
			out = append(out, finding{id, "gate/config.yaml", fmt.Sprintf("exemption for %s, which has no policy document in iam/", role)})
		}
		if writers[role] {
			out = append(out, finding{id, "gate/config.yaml", fmt.Sprintf("%s is both a registered writer and exempted", role)})
		}
	}
	return out
}

// --- H6 one write helper -------------------------------------------------------------------------------

var writeCalls = map[string]bool{"put_item": true, "update_item": true, "delete_item": true, "batch_write_item": true,
	"transact_write_items": true, "execute_statement": true, "batch_execute_statement": true, "execute_transaction": true,
	"batch_writer": true}

func checkLedgerWrite(v *repoView) []finding {
	const id = "H6-ledger-write"
	table := v.setting("ledger", "entries_table")
	module := v.setting("ledger", "write_module")
	var out []finding
	for _, f := range v.files {
		if f.rel == module {
			continue
		}
		toks := f.toks
		namesEntries := false
		for _, t := range toks {
			if (t.kind == tName && t.text == "ENTRIES_TABLE") || (t.kind == tString && !t.fstr && t.text == table) {
				namesEntries = true
				break
			}
		}
		for i, t := range toks {
			if !isOp(t, "(") || i == 0 || toks[i-1].kind != tName || !writeCalls[toks[i-1].text] {
				continue
			}
			closeAt := matching(toks, i)
			var verdicts []int // 1 entries, 0 not, -1 unknown
			for j := i + 1; j < closeAt; j++ {
				var value [2]int
				ok := false
				if isName(toks[j], "TableName") && isOp(toks[j+1], "=") && toks[j].depth == t.depth+1 {
					value, ok = [2]int{j + 2, j + 3}, true
				} else if toks[j].kind == tString && (toks[j].text == "TableName" || toks[j].text == "RequestItems") && j+1 < closeAt && isOp(toks[j+1], ":") {
					value, ok = [2]int{j + 2, j + 3}, true
					if toks[j].text == "RequestItems" && isOp(toks[j+2], "{") && j+3 < closeAt {
						value = [2]int{j + 3, j + 4}
					}
				}
				if !ok || value[0] >= closeAt {
					continue
				}
				vt := toks[value[0]]
				switch {
				case vt.kind == tString && !vt.fstr:
					if vt.text == table {
						verdicts = append(verdicts, 1)
					} else {
						verdicts = append(verdicts, 0)
					}
				case vt.kind == tName:
					last := vt.text
					k := value[0] + 1
					for k+1 < closeAt && isOp(toks[k], ".") && toks[k+1].kind == tName {
						last = toks[k+1].text
						k += 2
					}
					if strings.ToUpper(last) == last && strings.ContainsAny(last, "ABCDEFGHIJKLMNOPQRSTUVWXYZ") {
						if strings.Contains(last, "ENTRIES") {
							verdicts = append(verdicts, 1)
						} else {
							verdicts = append(verdicts, 0)
						}
					} else {
						verdicts = append(verdicts, -1)
					}
				default:
					verdicts = append(verdicts, -1)
				}
			}
			hit, unknown := false, len(verdicts) == 0
			for _, verdict := range verdicts {
				if verdict == 1 {
					hit = true
				}
				if verdict == -1 {
					unknown = true
				}
			}
			if hit || (unknown && namesEntries) {
				out = append(out, finding{id, at(f.rel, t.line), fmt.Sprintf("writes %s outside %s", table, module)})
			}
		}
	}
	return out
}
