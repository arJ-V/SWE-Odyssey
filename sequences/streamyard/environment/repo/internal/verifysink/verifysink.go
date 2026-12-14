// Package verifysink compares a sink's table with a recomputation from its topic (ADR 0009):
// `streamctl verify-sink <spec>`.
//
// A spec (internal/verifysink/specs/<name>.yaml) names the topic, the consumer group, the query
// that reads the table's rows for a set of keys, and the projector (Go, registered in this
// package) that folds the topic's records into the rows the table should hold. By default the
// range is the start of the topic up to the group's committed offsets, so a sink that is merely
// behind is not reported; --from and --to bound it by broker time.
package verifysink

import (
	"context"
	"embed"
	"fmt"
	"io"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
	"gopkg.in/yaml.v3"

	"streamyard/pkg/codec"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/stores"
	"streamyard/pkg/topics"
)

//go:embed specs/*.yaml
var specFS embed.FS

// Spec is one sink's spec.
type Spec struct {
	Name      string   `yaml:"name"`
	Topic     string   `yaml:"topic"`
	Group     string   `yaml:"group"`
	Projector string   `yaml:"projector"`
	Query     string   `yaml:"query"`   // $1 is the array of keys; returns key, then Columns in order
	Columns   []string `yaml:"columns"` // compared columns
	Doc       string   `yaml:"doc,omitempty"`
}

// LoadSpec reads a spec by name.
func LoadSpec(name string) (*Spec, error) {
	data, err := specFS.ReadFile("specs/" + name + ".yaml")
	if err != nil {
		names, _ := Names()
		return nil, fmt.Errorf("verify-sink: no spec %q (specs: %s)", name, strings.Join(names, ", "))
	}
	var s Spec
	if err := yaml.Unmarshal(data, &s); err != nil {
		return nil, fmt.Errorf("verify-sink: spec %s: %w", name, err)
	}
	return &s, nil
}

// Names lists the specs.
func Names() ([]string, error) {
	entries, err := specFS.ReadDir("specs")
	if err != nil {
		return nil, err
	}
	var out []string
	for _, e := range entries {
		out = append(out, strings.TrimSuffix(e.Name(), ".yaml"))
	}
	sort.Strings(out)
	return out, nil
}

// Row is a row as compared: column -> value rendered as text.
type Row map[string]string

// Env is what a projector gets.
type Env struct {
	Writers *codec.Writers
	Dir     *stores.Directory
}

// Projector folds records into the expected rows (key -> row; a nil row means the key must have
// no row).
type Projector interface {
	Apply(ctx context.Context, env *Env, rec *kgo.Record, expected map[string]Row) error
}

var projectors = map[string]func() Projector{}

// RegisterProjector registers a projector constructor.
func RegisterProjector(name string, mk func() Projector) { projectors[name] = mk }

// Options bound the range.
type Options struct {
	From time.Time
	To   time.Time
}

// Result is the outcome.
type Result struct {
	Records  int
	Expected int
	Matched  int
	Missing  []string
	Extra    []string
	Differ   []string
}

// OK reports whether the table agrees.
func (r *Result) OK() bool { return len(r.Missing)+len(r.Extra)+len(r.Differ) == 0 }

// Verify runs a spec.
func Verify(ctx context.Context, spec *Spec, pool *pgxpool.Pool, env *Env, opts Options, out io.Writer) (*Result, error) {
	mk, ok := projectors[spec.Projector]
	if !ok {
		return nil, fmt.Errorf("verify-sink: spec %s: no projector %q", spec.Name, spec.Projector)
	}
	proj := mk()
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return nil, err
	}
	defer cl.Close()
	topic := topics.Topic(spec.Topic)
	ends, err := kafkax.EndOffsets(ctx, adm, topic)
	if err != nil {
		return nil, err
	}
	upto := ends[topic]
	if spec.Group != "" && opts.To.IsZero() {
		got, err := adm.FetchOffsets(ctx, topics.Group(spec.Group))
		if err != nil {
			return nil, err
		}
		committed := map[int32]int64{}
		got.Each(func(o kadm.OffsetResponse) {
			if o.Topic == topic && o.At >= 0 {
				committed[o.Partition] = o.At
			}
		})
		upto = map[int32]int64{}
		for p := range ends[topic] {
			upto[p] = committed[p]
		}
	}
	if !opts.To.IsZero() {
		if upto, err = kafkax.OffsetsAt(ctx, adm, topic, opts.To); err != nil {
			return nil, err
		}
	}
	from := map[int32]int64{}
	if !opts.From.IsZero() {
		if from, err = kafkax.OffsetsAt(ctx, adm, topic, opts.From); err != nil {
			return nil, err
		}
	}
	assign := map[int32]kgo.Offset{}
	left := 0
	for p, end := range upto {
		if from[p] < end {
			assign[p] = kgo.NewOffset().At(from[p])
			left++
		}
	}
	res := &Result{}
	expected := map[string]Row{}
	if left > 0 {
		rd, err := kafkax.NewClient(kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: assign}),
			kgo.FetchMaxBytes(64<<20), kgo.FetchMaxPartitionBytes(16<<20))
		if err != nil {
			return nil, err
		}
		defer rd.Close()
		// Partition by partition, in offset order: the projector sees each partition's order.
		buf := map[int32][]*kgo.Record{}
		for left > 0 {
			pctx, cancel := context.WithTimeout(ctx, time.Minute)
			fs := rd.PollFetches(pctx)
			cancel()
			if ctx.Err() != nil {
				return nil, ctx.Err()
			}
			for _, r := range fs.Records() {
				if r.Offset >= upto[r.Partition] {
					continue
				}
				buf[r.Partition] = append(buf[r.Partition], r)
				if r.Offset == upto[r.Partition]-1 {
					left--
				}
			}
		}
		parts := make([]int32, 0, len(buf))
		for p := range buf {
			parts = append(parts, p)
		}
		sort.Slice(parts, func(i, j int) bool { return parts[i] < parts[j] })
		for _, p := range parts {
			for _, r := range buf[p] {
				res.Records++
				if err := proj.Apply(ctx, env, r, expected); err != nil {
					return nil, fmt.Errorf("verify-sink: %s/%d@%d: %w", topics.Strip(r.Topic), r.Partition, r.Offset, err)
				}
			}
		}
	}
	keys := make([]string, 0, len(expected))
	for k := range expected {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	actual := map[string]Row{}
	for i := 0; i < len(keys); i += 5000 {
		batch := keys[i:min(i+5000, len(keys))]
		rows, err := pool.Query(ctx, spec.Query, batch)
		if err != nil {
			return nil, fmt.Errorf("verify-sink: query: %w", err)
		}
		for rows.Next() {
			vals, err := rows.Values()
			if err != nil {
				rows.Close()
				return nil, err
			}
			row := Row{}
			for j, col := range spec.Columns {
				row[col] = render(vals[j+1])
			}
			actual[render(vals[0])] = row
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return nil, err
		}
	}
	for _, k := range keys {
		want := expected[k]
		got, have := actual[k]
		switch {
		case want == nil && have:
			res.Extra = append(res.Extra, k)
		case want == nil:
		case !have:
			res.Expected++
			res.Missing = append(res.Missing, k)
		default:
			res.Expected++
			var diffs []string
			for _, col := range spec.Columns {
				if w, ok := want[col]; ok && w != got[col] {
					diffs = append(diffs, fmt.Sprintf("%s: table %s, topic %s", col, got[col], w))
				}
			}
			if len(diffs) > 0 {
				res.Differ = append(res.Differ, k+" ("+strings.Join(diffs, "; ")+")")
			} else {
				res.Matched++
			}
		}
	}
	fmt.Fprintf(out, "verify-sink %s: %d records, %d rows expected, %d match, %d missing, %d differ, %d should not exist\n",
		spec.Name, res.Records, res.Expected, res.Matched, len(res.Missing), len(res.Differ), len(res.Extra))
	show := func(what string, list []string) {
		for i, k := range list {
			if i == 20 {
				fmt.Fprintf(out, "  ... %d more %s\n", len(list)-20, what)
				break
			}
			fmt.Fprintf(out, "  %s: %s\n", what, k)
		}
	}
	show("missing", res.Missing)
	show("differs", res.Differ)
	show("should not exist", res.Extra)
	return res, nil
}

func render(v any) string {
	switch t := v.(type) {
	case nil:
		return "null"
	case time.Time:
		return t.UTC().Format(time.RFC3339Nano)
	case []byte:
		return string(t)
	default:
		return fmt.Sprint(t)
	}
}

// Text renders a value as verify-sink compares it.
func Text(v any) string { return render(v) }
