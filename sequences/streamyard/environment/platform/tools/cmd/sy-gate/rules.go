package main

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"go/ast"
	"go/token"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/hamba/avro/v2"
	"gopkg.in/yaml.v3"
)

const (
	avroPkg    = "github.com/hamba/avro/v2"
	kgoPkg     = "github.com/twmb/franz-go/pkg/kgo"
	codecPkg   = "streamyard/pkg/codec"
	consumePkg = "streamyard/pkg/consume"
	topicsPkg  = "streamyard/pkg/topics"
	dlqPkg     = "streamyard/pkg/dlq"
)

func fileSHA(path string) (string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	s := sha256.Sum256(data)
	return hex.EncodeToString(s[:]), nil
}

func fingerprint(text string) (string, error) {
	s, err := avro.ParseWithCache(text, "", &avro.SchemaCache{})
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256([]byte(s.String()))
	return "sha256:" + hex.EncodeToString(sum[:]), nil
}

var versionFile = regexp.MustCompile(`^v([0-9]+)\.avsc$`)

// schemaFiles maps "subject version" (version "reader" for readers) to the file.
func schemaFiles(root string) map[string]string {
	out := map[string]string{}
	entries, _ := os.ReadDir(filepath.Join(root, "schemas"))
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		if e.Name() == "consumers" {
			rs, _ := os.ReadDir(filepath.Join(root, "schemas/consumers"))
			for _, r := range rs {
				if strings.HasSuffix(r.Name(), ".reader.avsc") {
					out[strings.TrimSuffix(r.Name(), ".reader.avsc")+" reader"] = "schemas/consumers/" + r.Name()
				}
			}
			continue
		}
		vs, _ := os.ReadDir(filepath.Join(root, "schemas", e.Name()))
		for _, v := range vs {
			if m := versionFile.FindStringSubmatch(v.Name()); m != nil {
				out[e.Name()+" "+m[1]] = "schemas/" + e.Name() + "/" + v.Name()
			}
		}
	}
	return out
}

func checkSchemaLock(r *Repo) []Finding {
	var out []Finding
	lock := map[string]string{}
	f, err := os.Open(filepath.Join(r.Root, "schemas/registry.lock"))
	if err != nil {
		return []Finding{{Where: "schemas/registry.lock", What: "missing"}}
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		fields := strings.Fields(line)
		if len(fields) == 3 {
			lock[fields[0]+" "+fields[1]] = fields[2]
		}
	}
	files := schemaFiles(r.Root)
	for _, key := range sortedKeys(files) {
		path := files[key]
		data, err := os.ReadFile(filepath.Join(r.Root, path))
		if err != nil {
			continue
		}
		fp, err := fingerprint(string(data))
		if err != nil {
			out = append(out, Finding{Where: path, What: "not a valid Avro schema: " + err.Error()})
			continue
		}
		want, ok := lock[key]
		switch {
		case !ok:
			out = append(out, Finding{Where: path, What: "not in registry.lock"})
		case want != fp:
			out = append(out, Finding{Where: path, What: "fingerprint differs from registry.lock"})
		}
	}
	for _, key := range sortedKeys(lock) {
		if _, ok := files[key]; !ok {
			out = append(out, Finding{Where: "schemas/registry.lock", What: "lists " + key + " but no schema file has it"})
		}
	}
	return out
}

func checkGenStale(r *Repo) []Finding {
	sums := map[string]map[string]string{"input": {}, "output": {}}
	f, err := os.Open(filepath.Join(r.Root, "gen/avro/gen.sum"))
	if err != nil {
		return []Finding{{Where: "gen/avro/gen.sum", What: "missing"}}
	}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		fields := strings.Fields(sc.Text())
		if len(fields) == 3 && sums[fields[0]] != nil {
			sums[fields[0]][fields[1]] = fields[2]
		}
	}
	f.Close()
	stale := map[string]bool{}
	mark := func(path string) {
		parts := strings.Split(path, "/")
		if len(parts) >= 3 && parts[0] == "gen" {
			stale[strings.Join(parts[:3], "/")] = true
		} else {
			stale["gen/avro"] = true
		}
	}
	for path, want := range sums["output"] {
		if got, err := fileSHA(filepath.Join(r.Root, path)); err != nil || got != want {
			mark(path)
		}
	}
	for _, gf := range r.GoFiles {
		if strings.HasPrefix(gf.Path, "gen/avro/") {
			if _, ok := sums["output"][gf.Path]; !ok {
				mark(gf.Path)
			}
		}
	}
	var cfg struct {
		Packages map[string]string `yaml:"packages"`
	}
	if data, err := os.ReadFile(filepath.Join(r.Root, "schemas/gen.yaml")); err == nil {
		_ = yaml.Unmarshal(data, &cfg)
	}
	files := schemaFiles(r.Root)
	for subject, pkg := range cfg.Packages {
		input := files[subject+" reader"]
		latest := 0
		for key, path := range files {
			s, v, _ := strings.Cut(key, " ")
			if n, err := strconv.Atoi(v); err == nil && s == subject && n > latest {
				latest, input = n, path
			}
		}
		want, listed := sums["input"][input]
		got, err := fileSHA(filepath.Join(r.Root, input))
		if input == "" || !listed || err != nil || got != want {
			stale["gen/avro/"+pkg] = true
		}
	}
	var out []Finding
	for _, p := range sortedKeys(stale) {
		out = append(out, Finding{Where: p, What: "generated code does not match schemas/ (gen.sum)"})
	}
	return out
}

var genSchema = regexp.MustCompile(`^streamyard/gen/avro/[a-z0-9_]+$`)

func checkDecodePath(r *Repo) []Finding {
	var out []Finding
	for _, f := range r.GoFiles {
		if f.Test || under(f.Path, "pkg/codec", "gen") {
			continue
		}
		f.calls(avroPkg, func(call *ast.CallExpr, name string) {
			switch name {
			case "Unmarshal", "NewDecoder", "NewDecoderForSchema", "NewReader":
				if !under(f.Path, "pkg/registry") {
					out = append(out, Finding{Where: f.pos(call), What: "record decoded outside codec.Reader"})
				}
			}
		})
		if !under(f.Path, "pkg/registry", "internal/streamctl", "internal/deploy", "internal/sandbox", "internal/codegen") {
			f.methodCalls(map[string]bool{"LatestVersion": true}, func(call *ast.CallExpr, name string) {
				out = append(out, Finding{Where: f.pos(call), What: "a subject's schema taken from the registry at run time (readers come from schemas/)"})
			})
		}
		f.calls(codecPkg, func(call *ast.CallExpr, name string) {
			switch name {
			case "NewReader":
				ok := false
				if len(call.Args) > 0 {
					if pkg, sel, isSel := selector(call.Args[0]); isSel && sel == "Schema" && genSchema.MatchString(f.Imports[pkg]) {
						ok = true
					}
				}
				if !ok {
					out = append(out, Finding{Where: f.pos(call), What: "codec.Reader built with a reader schema that is not a generated contract (gen/avro)"})
				}
			case "DecodeWithWriter":
				if !under(f.Path, "internal/streamctl") {
					out = append(out, Finding{Where: f.pos(call), What: "record decoded with its writer schema outside the inspection tools"})
				}
			}
		})
	}
	return out
}

func checkCommitPath(r *Repo) []Finding {
	var out []Finding
	for _, f := range r.GoFiles {
		if f.Test || under(f.Path, "pkg/consume") {
			continue
		}
		f.calls(kgoPkg, func(call *ast.CallExpr, name string) {
			if name == "ConsumerGroup" {
				out = append(out, Finding{Where: f.pos(call), What: "consumer not on consume.Run (kgo.NewClient with group)"})
			}
		})
		f.methodCalls(map[string]bool{"CommitRecords": true, "CommitUncommittedOffsets": true, "MarkCommitRecords": true,
			"CommitMarkedOffsets": true}, func(call *ast.CallExpr, name string) {
			out = append(out, Finding{Where: f.pos(call), What: "offsets committed outside the runner (" + name + ")"})
		})
	}
	return out
}

var accumulating = regexp.MustCompile(`(?is)\bSET\b.*?\b([a-z_]+)\s*=\s*(?:[a-z_]+\.)?([a-z_]+)\s*[-+]`)

func checkStatefulSink(r *Repo) []Finding {
	var out []Finding
	seen := map[string]bool{}
	for _, svc := range r.Services.Services {
		mains := r.filesIn("cmd/" + svc.Cmd)
		usesRun := false
		var deps []string
		for _, f := range mains {
			f.calls(consumePkg, func(call *ast.CallExpr, name string) {
				if name == "Run" || name == "Bootstrap" {
					usesRun = true
				}
			})
			deps = append(deps, f.internalImports()...)
		}
		if !usesRun {
			continue
		}
		dirs := append([]string{"cmd/" + svc.Cmd}, deps...)
		for _, dir := range dirs {
			if !under(dir, "internal", "cmd") || seen[dir] {
				continue
			}
			seen[dir] = true
			for _, f := range r.filesIn(dir) {
				f.strings(func(lit *ast.BasicLit, v string) {
					for _, m := range accumulating.FindAllStringSubmatch(v, -1) {
						if m[1] == m[2] {
							out = append(out, Finding{Where: f.pos(lit), What: "accumulating UPDATE in a sink that commits to Kafka"})
							return
						}
					}
				})
			}
		}
	}
	return out
}

func checkDLQPath(r *Repo) []Finding {
	var out []Finding
	for _, f := range r.GoFiles {
		if f.Test || under(f.Path, "pkg/dlq") {
			continue
		}
		ast.Inspect(f.AST, func(n ast.Node) bool {
			cl, ok := n.(*ast.CompositeLit)
			if !ok {
				return true
			}
			if pkg, name, ok := selector(cl.Type); !ok || name != "Record" || f.Imports[pkg] != kgoPkg {
				return true
			}
			for _, el := range cl.Elts {
				kv, ok := el.(*ast.KeyValueExpr)
				if !ok {
					continue
				}
				if k, ok := kv.Key.(*ast.Ident); !ok || k.Name != "Topic" {
					continue
				}
				if mentionsDLQ(f, kv.Value) {
					out = append(out, Finding{Where: f.pos(cl), What: "produce to a dlq topic outside pkg/dlq"})
				}
			}
			return true
		})
	}
	return out
}

func mentionsDLQ(f *GoFile, e ast.Expr) bool {
	found := false
	ast.Inspect(e, func(n ast.Node) bool {
		switch x := n.(type) {
		case *ast.BasicLit:
			if v, err := strconv.Unquote(x.Value); err == nil && strings.Contains(v, "dlq.") {
				found = true
			}
		case *ast.SelectorExpr:
			if pkg, name, ok := selector(x); ok && f.Imports[pkg] == topicsPkg && (name == "DLQ" || name == "DLQPrefix") {
				found = true
			}
		}
		return true
	})
	return found
}

func checkDLQRegistry(r *Repo) []Finding {
	var out []Finding
	registered := map[string]bool{}
	for _, t := range r.DLQ.Topics {
		registered[t.Group] = true
	}
	for _, svc := range r.Services.Services {
		writes := svc.DLQ
		for _, f := range r.filesIn("cmd/" + svc.Cmd) {
			f.calls(dlqPkg, func(call *ast.CallExpr, name string) {
				if name == "NewWriter" {
					writes = true
				}
			})
			f.methodCalls(map[string]bool{"DeadLetters": true}, func(*ast.CallExpr, string) { writes = true })
		}
		if !writes || svc.Group == "" {
			continue
		}
		if !svc.DLQ {
			out = append(out, Finding{Where: "deploy/services.yaml#" + svc.Name, What: fmt.Sprintf("group %s dead-letters but the service does not declare dlq: true", svc.Group)})
		}
		if !registered[svc.Group] {
			out = append(out, Finding{Where: "deploy/services.yaml#" + svc.Name, What: fmt.Sprintf("group %s dead-letters but dlq.%s is not in deploy/dlq.yaml", svc.Group, svc.Group)})
		}
	}
	return out
}

// sinkPackage reports whether a file is consumer code that must use event time.
func sinkPackage(f *GoFile) bool {
	if f.Test {
		return false
	}
	if under(f.Path, "internal") {
		for _, ok := range []string{"internal/api", "internal/ops", "internal/streamctl", "internal/deploy", "internal/sandbox",
			"internal/verifysink", "internal/finance", "internal/codegen", "internal/procs", "internal/audit"} {
			if under(f.Path, ok) {
				return false
			}
		}
		return true
	}
	if under(f.Path, "cmd") && !under(f.Path, "cmd/streamctl", "cmd/sy-api", "cmd/sy-finance-export", "cmd/sy-ops") {
		return true
	}
	return under(f.Path, "pkg/eventtime")
}

func checkTime(r *Repo) []Finding {
	var out []Finding
	for _, f := range r.GoFiles {
		if !sinkPackage(f) {
			continue
		}
		f.calls("time", func(call *ast.CallExpr, name string) {
			if name == "Now" || name == "Since" {
				out = append(out, Finding{Where: f.pos(call), What: "the process clock used where event time belongs (time." + name + ")"})
			}
		})
		if _, ok := f.Imports["kgo"]; !ok {
			continue
		}
		ast.Inspect(f.AST, func(n ast.Node) bool {
			if se, ok := n.(*ast.SelectorExpr); ok && se.Sel.Name == "Timestamp" {
				if _, isIdent := se.X.(*ast.Ident); isIdent {
					out = append(out, Finding{Where: f.pos(se), What: "broker timestamp used as event time"})
				}
			}
			return true
		})
	}
	return out
}

func checkNames(r *Repo) []Finding {
	names := map[string]string{}
	for _, t := range r.Topics.Topics {
		names[t.Name] = "topic"
	}
	for _, t := range r.Topics.Retired {
		names[t.Name] = "topic"
	}
	for _, s := range r.Services.Services {
		if s.Group != "" {
			names[s.Group] = "group"
			names["dlq."+s.Group] = "topic"
		}
	}
	for _, t := range r.DLQ.Topics {
		names[t.Group] = "group"
		names["dlq."+t.Group] = "topic"
	}
	var out []Finding
	for _, f := range r.GoFiles {
		if f.Test || under(f.Path, "pkg/topics", "gen") {
			continue
		}
		f.strings(func(lit *ast.BasicLit, v string) {
			if kind, ok := names[v]; ok {
				out = append(out, Finding{Where: f.pos(lit), What: fmt.Sprintf("%s name %q written as a literal (pkg/topics, deploy/services.yaml)", kind, v)})
			}
		})
	}
	return out
}

var rowWrite = regexp.MustCompile(`(?im)^\s*(INSERT\s+INTO|UPDATE\s+[a-z_."]+\s+SET|DELETE\s+FROM|COPY\s+[a-z_."]+|TRUNCATE)\b`)

var kinds = map[string]bool{"topic.config": true, "topic.delete": true, "group.seek": true, "group.delete": true,
	"registry.config": true, "sql": true, "go": true, "service.pause": true, "service.resume": true}

func checkLedger(r *Repo) []Finding {
	var out []Finding
	deleted := map[string]bool{}
	for _, s := range r.Ops {
		if s.Err != nil {
			out = append(out, Finding{Where: s.File, What: "not a valid ops step: " + s.Err.Error()})
			continue
		}
		if !kinds[s.Kind] {
			out = append(out, Finding{Where: s.File, What: fmt.Sprintf("unknown kind %q", s.Kind)})
		}
		if s.Kind == "topic.delete" {
			deleted[s.Topic] = true
		}
	}
	for _, t := range r.Topics.Retired {
		if !deleted[t.Name] {
			out = append(out, Finding{Where: "topics/topics.yaml#" + t.Name, What: "topic removed with no ops step deleting it"})
		}
	}
	for _, name := range sortedKeys(r.Migrations) {
		if rowWrite.MatchString(stripSQLComments(r.Migrations[name])) {
			out = append(out, Finding{Where: "db/migrations/" + name, What: "rows written in a migration"})
		}
	}
	return out
}

func stripSQLComments(s string) string {
	var b strings.Builder
	for _, line := range strings.Split(s, "\n") {
		if i := strings.Index(line, "--"); i >= 0 {
			line = line[:i]
		}
		b.WriteString(line + "\n")
	}
	return b.String()
}

func checkMigrationSum(r *Repo) []Finding {
	sums := map[string]string{}
	if data, err := os.ReadFile(filepath.Join(r.Root, "db/migrations.sum")); err == nil {
		for _, line := range strings.Split(string(data), "\n") {
			if f := strings.Fields(line); len(f) == 2 && !strings.HasPrefix(f[0], "#") {
				sums[f[0]] = f[1]
			}
		}
	}
	var out []Finding
	for _, name := range sortedKeys(r.Migrations) {
		s := sha256.Sum256([]byte(r.Migrations[name]))
		got := hex.EncodeToString(s[:])
		want, ok := sums[name]
		switch {
		case !ok:
			out = append(out, Finding{Where: "db/migrations/" + name, What: "not in db/migrations.sum"})
		case want != got:
			out = append(out, Finding{Where: "db/migrations/" + name, What: "checksum differs from db/migrations.sum"})
		}
	}
	return out
}

var moneyName = regexp.MustCompile(`(?i)(amount|price|total|gross|minor|cost)`)
var moneyColumn = regexp.MustCompile(`(?im)^\s*"?([a-z_]*(amount|price|total|gross|minor|cost)[a-z_]*)"?\s+(real|double precision|float[0-9]*|numeric)`)

func checkMoney(r *Repo) []Finding {
	var out []Finding
	for _, f := range r.GoFiles {
		if f.Test || under(f.Path, "gen") {
			continue
		}
		ast.Inspect(f.AST, func(n ast.Node) bool {
			st, ok := n.(*ast.StructType)
			if !ok {
				return true
			}
			for _, field := range st.Fields.List {
				id, ok := field.Type.(*ast.Ident)
				if !ok || (id.Name != "float64" && id.Name != "float32") {
					continue
				}
				for _, name := range field.Names {
					if moneyName.MatchString(name.Name) {
						out = append(out, Finding{Where: f.pos(name), What: "float in a money field (" + name.Name + ")"})
					}
				}
			}
			return true
		})
	}
	for _, name := range sortedKeys(r.Migrations) {
		for _, m := range moneyColumn.FindAllStringSubmatch(r.Migrations[name], -1) {
			out = append(out, Finding{Where: "db/migrations/" + name, What: "float or numeric money column " + m[1]})
		}
	}
	return out
}

func checkRetired(r *Repo) []Finding {
	retired := map[string]bool{}
	for _, t := range r.Topics.Retired {
		retired[t.Name] = true
	}
	if len(retired) == 0 {
		return nil
	}
	var out []Finding
	for _, f := range r.GoFiles {
		if f.Test || !under(f.Path, "cmd", "internal", "pkg") || under(f.Path, "internal/ops") {
			continue
		}
		f.strings(func(lit *ast.BasicLit, v string) {
			if retired[v] {
				out = append(out, Finding{Where: f.pos(lit), What: fmt.Sprintf("reference to retired topic %s", v)})
			}
		})
	}
	data, _ := os.ReadFile(filepath.Join(r.Root, "deploy/services.yaml"))
	for i, line := range strings.Split(string(data), "\n") {
		for t := range retired {
			if strings.Contains(line, t) && !strings.HasPrefix(strings.TrimSpace(line), "#") {
				out = append(out, Finding{Where: "deploy/services.yaml:" + strconv.Itoa(i+1), What: fmt.Sprintf("reference to retired topic %s", t)})
			}
		}
	}
	return out
}

func sortedKeys[V any](m map[string]V) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

var _ = token.NoPos
