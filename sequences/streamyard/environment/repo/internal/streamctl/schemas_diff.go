package streamctl

// `streamctl schemas diff`: what changed between two schemas, field by field, and whether each
// can read data written with the other (Avro schema resolution, as codec.Reader applies it).
//
//	schemas diff SUBJECT            every registered version against the one before it
//	schemas diff FROM TO            two schemas, each one of:
//	    SUBJECT                     the subject's latest registered version
//	    SUBJECT@N                   version N of the subject
//	    id:N                        the schema with global id N
//	    PATH.avsc                   a schema file (a new vN.avsc, a reader in schemas/consumers/)
//
// Owned subjects are looked up in the current namespace first (a sandbox registers its own), then
// under their plain name. The diff reads the registry; it never registers anything.

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"github.com/hamba/avro/v2"

	"streamyard/pkg/registry"
	"streamyard/pkg/topics"
)

func init() {
	extend("schemas", "diff", "diff SUBJECT | diff FROM TO (SUBJECT[@N] | id:N | FILE.avsc)", runSchemasDiff)
}

// schemaSide is one side of a diff: its label and its text.
type schemaSide struct {
	label string
	text  string
}

func runSchemasDiff(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("schemas diff"), args)
	if err != nil {
		return err
	}
	if len(pos) < 1 || len(pos) > 2 {
		return usage("usage: streamctl schemas diff SUBJECT | diff FROM TO (each SUBJECT, SUBJECT@N, id:N or FILE.avsc)")
	}
	var reg *registry.Client
	needRegistry := false
	for _, p := range pos {
		if !strings.HasSuffix(p, ".avsc") {
			needRegistry = true
		}
	}
	if needRegistry {
		if reg, err = registry.FromEnv(); err != nil {
			return err
		}
	}
	if len(pos) == 1 {
		if strings.HasSuffix(pos[0], ".avsc") || strings.HasPrefix(pos[0], "id:") || strings.Contains(pos[0], "@") {
			return usage("schemas diff with one argument takes a subject (its history); give two to compare")
		}
		return diffHistory(ctx, c, reg, pos[0])
	}
	from, err := loadSchemaSide(ctx, c, reg, pos[0])
	if err != nil {
		return err
	}
	to, err := loadSchemaSide(ctx, c, reg, pos[1])
	if err != nil {
		return err
	}
	return printSchemaDiff(c, from, to)
}

// resolveSubject returns the subject as registered: in the namespace when it is there.
func resolveSubject(ctx context.Context, reg *registry.Client, subject string) (string, []int, error) {
	if ns := topics.Subject(subject); ns != subject {
		if vs, err := reg.Versions(ctx, ns); err == nil && len(vs) > 0 {
			return ns, vs, nil
		}
	}
	vs, err := reg.Versions(ctx, subject)
	if err != nil {
		if registry.IsNotFound(err) {
			return "", nil, fmt.Errorf("schemas diff: no subject %s in the registry (streamctl schemas list)", subject)
		}
		return "", nil, err
	}
	return subject, vs, nil
}

func loadSchemaSide(ctx context.Context, c *cli, reg *registry.Client, spec string) (schemaSide, error) {
	switch {
	case strings.HasSuffix(spec, ".avsc"):
		path := spec
		if !filepath.IsAbs(path) {
			if _, err := os.Stat(path); err != nil {
				path = filepath.Join(c.repo(), spec)
			}
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return schemaSide{}, fmt.Errorf("schemas diff: %w", err)
		}
		return schemaSide{label: spec, text: string(data)}, nil
	case strings.HasPrefix(spec, "id:"):
		id, err := strconv.Atoi(strings.TrimPrefix(spec, "id:"))
		if err != nil {
			return schemaSide{}, usage("schema ids are numbers: id:N")
		}
		text, err := reg.SchemaByID(ctx, id)
		if err != nil {
			return schemaSide{}, fmt.Errorf("schemas diff: id %d: %w", id, err)
		}
		label := fmt.Sprintf("id %d", id)
		if svs, err := reg.SubjectsOfID(ctx, id); err == nil && len(svs) > 0 {
			var names []string
			for _, sv := range svs {
				names = append(names, fmt.Sprintf("%s v%d", sv.Subject, sv.Version))
			}
			label += " (" + strings.Join(names, ", ") + ")"
		}
		return schemaSide{label: label, text: text}, nil
	}
	subject, version, hasVersion := strings.Cut(spec, "@")
	name, vs, err := resolveSubject(ctx, reg, subject)
	if err != nil {
		return schemaSide{}, err
	}
	v := vs[len(vs)-1]
	if hasVersion && version != "latest" {
		if v, err = strconv.Atoi(strings.TrimPrefix(version, "v")); err != nil {
			return schemaSide{}, usage("a version is a number: %s@N", subject)
		}
	}
	sv, err := reg.Version(ctx, name, v)
	if err != nil {
		return schemaSide{}, fmt.Errorf("schemas diff: %s version %d: %w", name, v, err)
	}
	return schemaSide{label: fmt.Sprintf("%s v%d (id %d)", name, sv.Version, sv.ID), text: sv.Schema}, nil
}

func diffHistory(ctx context.Context, c *cli, reg *registry.Client, subject string) error {
	name, vs, err := resolveSubject(ctx, reg, subject)
	if err != nil {
		return err
	}
	level, _ := reg.Compatibility(ctx, name)
	if level == "" {
		level = "the registry's default"
	}
	c.printf("subject %s: %d version(s), compatibility %s\n", name, len(vs), level)
	if len(vs) == 1 {
		c.printf("one version: nothing to compare\n")
		return nil
	}
	var prev schemaSide
	for i, v := range vs {
		sv, err := reg.Version(ctx, name, v)
		if err != nil {
			return err
		}
		cur := schemaSide{label: fmt.Sprintf("%s v%d (id %d)", name, sv.Version, sv.ID), text: sv.Schema}
		if i > 0 {
			c.printf("\n")
			if err := printSchemaDiff(c, prev, cur); err != nil {
				return err
			}
		}
		prev = cur
	}
	return nil
}

// printSchemaDiff prints the changes from one schema to the other and the resolution verdicts.
func printSchemaDiff(c *cli, from, to schemaSide) error {
	a, err := avro.ParseWithCache(from.text, "", &avro.SchemaCache{})
	if err != nil {
		return fmt.Errorf("schemas diff: %s: %w", from.label, err)
	}
	b, err := avro.ParseWithCache(to.text, "", &avro.SchemaCache{})
	if err != nil {
		return fmt.Errorf("schemas diff: %s: %w", to.label, err)
	}
	c.printf("--- %s\n+++ %s\n", from.label, to.label)
	changes := diffSchemas(a, b)
	if len(changes) == 0 {
		c.printf("no changes\n")
	}
	for _, ch := range changes {
		c.printf("%s\n", ch)
	}
	compat := avro.NewSchemaCompatibility()
	verdict := func(err error) string {
		if err == nil {
			return "yes"
		}
		return "no: " + err.Error()
	}
	c.printf("the new reads data written with the old (backward): %s\n", verdict(compat.Compatible(b, a)))
	c.printf("the old reads data written with the new (forward):  %s\n", verdict(compat.Compatible(a, b)))
	return nil
}

// namedTypes collects every record, enum and fixed type of a schema by full name, in the order
// they are first met.
func namedTypes(s avro.Schema) ([]string, map[string]avro.NamedSchema) {
	var order []string
	byName := map[string]avro.NamedSchema{}
	var walk func(avro.Schema)
	walk = func(s avro.Schema) {
		switch t := s.(type) {
		case *avro.RefSchema:
			walk(t.Schema())
		case *avro.RecordSchema:
			if _, seen := byName[t.FullName()]; seen {
				return
			}
			byName[t.FullName()] = t
			order = append(order, t.FullName())
			for _, f := range t.Fields() {
				walk(f.Type())
			}
		case *avro.EnumSchema:
			if _, seen := byName[t.FullName()]; !seen {
				byName[t.FullName()] = t
				order = append(order, t.FullName())
			}
		case *avro.FixedSchema:
			if _, seen := byName[t.FullName()]; !seen {
				byName[t.FullName()] = t
				order = append(order, t.FullName())
			}
		case *avro.ArraySchema:
			walk(t.Items())
		case *avro.MapSchema:
			walk(t.Values())
		case *avro.UnionSchema:
			for _, x := range t.Types() {
				walk(x)
			}
		}
	}
	walk(s)
	return order, byName
}

// typeText is a compact form of a type: named types by full name (their own changes are listed
// under their names), containers with their items, logical types after their base type.
func typeText(s avro.Schema) string {
	switch t := s.(type) {
	case *avro.RefSchema:
		return t.Schema().FullName()
	case avro.NamedSchema:
		return t.FullName()
	case *avro.ArraySchema:
		return "array<" + typeText(t.Items()) + ">"
	case *avro.MapSchema:
		return "map<" + typeText(t.Values()) + ">"
	case *avro.UnionSchema:
		parts := make([]string, 0, len(t.Types()))
		for _, x := range t.Types() {
			parts = append(parts, typeText(x))
		}
		return "[" + strings.Join(parts, ", ") + "]"
	case *avro.PrimitiveSchema:
		if l := t.Logical(); l != nil {
			if d, ok := l.(*avro.DecimalLogicalSchema); ok {
				return fmt.Sprintf("%s(decimal %d,%d)", t.Type(), d.Precision(), d.Scale())
			}
			return fmt.Sprintf("%s(%s)", t.Type(), l.Type())
		}
		return string(t.Type())
	}
	return string(s.Type())
}

func defaultText(f *avro.Field) string {
	if !f.HasDefault() {
		return "no default"
	}
	d := f.Default()
	if d == nil {
		return "default null"
	}
	data, err := json.Marshal(d)
	if err != nil {
		return fmt.Sprintf("default %v", d)
	}
	return "default " + string(data)
}

func quoted(s string) string {
	if s == "" {
		return "(none)"
	}
	return strconv.Quote(s)
}

// diffSchemas lists the changes from a to b, one line each, grouped by named type.
func diffSchemas(a, b avro.Schema) []string {
	var out []string
	if typeText(a) != typeText(b) {
		out = append(out, fmt.Sprintf("~ top-level type %s -> %s", typeText(a), typeText(b)))
	}
	orderA, inA := namedTypes(a)
	orderB, inB := namedTypes(b)
	for _, name := range orderA {
		if _, ok := inB[name]; !ok {
			out = append(out, fmt.Sprintf("- %s %s", inA[name].Type(), name))
		}
	}
	for _, name := range orderB {
		x, ok := inA[name]
		y := inB[name]
		if !ok {
			out = append(out, fmt.Sprintf("+ %s %s", y.Type(), name))
			if r, isRecord := y.(*avro.RecordSchema); isRecord {
				for _, f := range r.Fields() {
					out = append(out, fmt.Sprintf("    field %s: %s, %s", f.Name(), typeText(f.Type()), defaultText(f)))
				}
			}
			if e, isEnum := y.(*avro.EnumSchema); isEnum {
				out = append(out, "    symbols "+strings.Join(e.Symbols(), ", "))
			}
			continue
		}
		if x.Type() != y.Type() {
			out = append(out, fmt.Sprintf("~ %s: %s -> %s", name, x.Type(), y.Type()))
			continue
		}
		var lines []string
		switch xt := x.(type) {
		case *avro.RecordSchema:
			lines = diffRecord(xt, y.(*avro.RecordSchema))
		case *avro.EnumSchema:
			lines = diffEnum(xt, y.(*avro.EnumSchema))
		case *avro.FixedSchema:
			if yt := y.(*avro.FixedSchema); xt.Size() != yt.Size() {
				lines = append(lines, fmt.Sprintf("  ~ size %d -> %d", xt.Size(), yt.Size()))
			}
		}
		if al := diffList(x.Aliases(), y.Aliases()); al != "" {
			lines = append(lines, "  ~ aliases "+al)
		}
		if len(lines) > 0 {
			out = append(out, fmt.Sprintf("%s %s", x.Type(), name))
			out = append(out, lines...)
		}
	}
	return out
}

func diffRecord(x, y *avro.RecordSchema) []string {
	var lines []string
	if x.Doc() != y.Doc() {
		lines = append(lines, fmt.Sprintf("  ~ doc %s -> %s", quoted(x.Doc()), quoted(y.Doc())))
	}
	byName := map[string]*avro.Field{}
	for _, f := range x.Fields() {
		byName[f.Name()] = f
	}
	matched := map[string]bool{}
	for _, g := range y.Fields() {
		f, ok := byName[g.Name()]
		if !ok {
			// A field renamed with an alias keeps resolving from the old name.
			for _, alias := range g.Aliases() {
				if old, found := byName[alias]; found && !matched[alias] {
					f, ok = old, true
					lines = append(lines, fmt.Sprintf("  ~ field %s renamed %s (alias)", alias, g.Name()))
					break
				}
			}
		}
		if !ok {
			lines = append(lines, fmt.Sprintf("  + field %s: %s, %s%s", g.Name(), typeText(g.Type()), defaultText(g), docSuffix(g.Doc())))
			continue
		}
		matched[f.Name()] = true
		if ta, tb := typeText(f.Type()), typeText(g.Type()); ta != tb {
			lines = append(lines, fmt.Sprintf("  ~ field %s: type %s -> %s", g.Name(), ta, tb))
		}
		if da, db := defaultText(f), defaultText(g); da != db {
			lines = append(lines, fmt.Sprintf("  ~ field %s: %s -> %s", g.Name(), da, db))
		}
		if f.Doc() != g.Doc() {
			lines = append(lines, fmt.Sprintf("  ~ field %s: doc %s -> %s", g.Name(), quoted(f.Doc()), quoted(g.Doc())))
		}
		if al := diffList(f.Aliases(), g.Aliases()); al != "" {
			lines = append(lines, fmt.Sprintf("  ~ field %s: aliases %s", g.Name(), al))
		}
	}
	for _, f := range x.Fields() {
		if !matched[f.Name()] {
			lines = append(lines, fmt.Sprintf("  - field %s: %s, %s", f.Name(), typeText(f.Type()), defaultText(f)))
		}
	}
	if sameSet(fieldNames(x), fieldNames(y)) && strings.Join(fieldNames(x), ",") != strings.Join(fieldNames(y), ",") {
		lines = append(lines, "  ~ fields reordered (resolution matches fields by name)")
	}
	return lines
}

func diffEnum(x, y *avro.EnumSchema) []string {
	var lines []string
	if x.Doc() != y.Doc() {
		lines = append(lines, fmt.Sprintf("  ~ doc %s -> %s", quoted(x.Doc()), quoted(y.Doc())))
	}
	have := map[string]bool{}
	for _, s := range x.Symbols() {
		have[s] = true
	}
	want := map[string]bool{}
	for _, s := range y.Symbols() {
		want[s] = true
		if !have[s] {
			lines = append(lines, "  + symbol "+s)
		}
	}
	for _, s := range x.Symbols() {
		if !want[s] {
			lines = append(lines, "  - symbol "+s)
		}
	}
	if sameSet(x.Symbols(), y.Symbols()) && strings.Join(x.Symbols(), ",") != strings.Join(y.Symbols(), ",") {
		lines = append(lines, "  ~ symbols reordered")
	}
	da, db := "(none)", "(none)"
	if x.HasDefault() {
		da = x.Default()
	}
	if y.HasDefault() {
		db = y.Default()
	}
	if da != db {
		lines = append(lines, fmt.Sprintf("  ~ default %s -> %s", da, db))
	}
	return lines
}

func docSuffix(doc string) string {
	if doc == "" {
		return ""
	}
	return ", doc " + strconv.Quote(doc)
}

func fieldNames(r *avro.RecordSchema) []string {
	out := make([]string, 0, len(r.Fields()))
	for _, f := range r.Fields() {
		out = append(out, f.Name())
	}
	return out
}

func sameSet(a, b []string) bool {
	if len(a) != len(b) {
		return false
	}
	x, y := append([]string{}, a...), append([]string{}, b...)
	sort.Strings(x)
	sort.Strings(y)
	return strings.Join(x, "\x00") == strings.Join(y, "\x00")
}

// diffList describes the change from one list of names to another ("" if none).
func diffList(a, b []string) string {
	if sameSet(a, b) {
		return ""
	}
	in := map[string]bool{}
	for _, x := range a {
		in[x] = true
	}
	var parts []string
	for _, x := range b {
		if !in[x] {
			parts = append(parts, "+"+x)
		}
		delete(in, x)
	}
	var gone []string
	for x := range in {
		gone = append(gone, "-"+x)
	}
	sort.Strings(gone)
	return strings.Join(append(parts, gone...), " ")
}
