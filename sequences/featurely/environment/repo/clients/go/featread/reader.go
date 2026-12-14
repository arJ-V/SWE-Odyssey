// Package featread reads feature values straight from featurely's online store, for Go services
// that do not run the Python SDK: Risk's order service reads customer values here on every order
// (ADR 0013).
//
// It reads a version where registry/registry.lock says the version lives (its slot, ADR 0001),
// decodes it with the store's codec (ADR 0003) and returns what is there:
//
//	cat, _ := catalog.Load("featread-catalog/")          // `featctl registry show REF --json`, per ref
//	store, _ := featread.OpenRedis(url, 4)
//	reader, _ := featread.New(store, cat)
//	rows, _ := reader.Get(ctx, []string{"c_000123"}, []string{"customer_refunds_90d@1"})
//	rows["c_000123"]["customer_refunds_90d@1"].Value     // codec.Value; Missing when nothing is stored
//
// What it does not do, on purpose:
//
//   - fill missing values. A missing value comes back missing, with the version's policy name.
//     featurely/policy.py is the only code that fills (ADR 0004); a service applies its own rule
//     for a missing input and owns it.
//   - decide whether a value is current. A batch value comes back with the cutoff of the run that
//     wrote it, read from the slot's cutoff part; what to do with an old one is the service's call.
//   - write. The reader sends HMGET, GET and SCAN only.
//
// New refuses a catalog whose slots this package's encoder (package keys) would not build: the
// lock and the encoder disagree only when featread is older or newer than the release the catalog
// came from, and reading by either then risks reading another version's data.
package featread

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"featurely/clients/go/featread/catalog"
	"featurely/clients/go/featread/codec"
	"featurely/clients/go/featread/keys"
)

// Aggregations are how this reader turns a streaming version's counters, summed per input over its
// window, into a value. A version with another aggregation is refused, never guessed at.
var Aggregations = map[string]func(totals map[string]int64, inputs []string) codec.Value{
	"sum": func(totals map[string]int64, inputs []string) codec.Value {
		var n int64
		for _, in := range inputs {
			n += totals[in]
		}
		return codec.Value{Tag: codec.TagInt, Int: n}
	},
}

// Errors.
var (
	ErrNotServed   = errors.New("not served online")
	ErrUnsupported = errors.New("not supported by this reader")
	ErrKeyFormat   = errors.New("the online store's key format is not this reader's")
)

// SlotError lists the versions whose locked slot this package's encoder does not build.
type SlotError struct {
	Mismatches []SlotMismatch
}

// SlotMismatch is one version whose lock and encoder disagree.
type SlotMismatch struct {
	Ref     string
	Locked  keys.Slot
	Encoder keys.Slot
}

func (e *SlotError) Error() string {
	var b strings.Builder
	b.WriteString("featread's encoder and the lock disagree (update featread to the release the catalog came from):")
	for _, m := range e.Mismatches {
		fmt.Fprintf(&b, "\n  %s: lock %s; encoder %s", m.Ref, m.Locked, m.Encoder)
	}
	return b.String()
}

// Result is one version's value for one entity.
type Result struct {
	Ref     string
	Value   codec.Value // codec.Missing when nothing is stored
	Present bool        // a value (or, for a streaming version, a counter) was stored
	Policy  string      // the version's missing_value_policy, for the caller's rule (ADR 0004)
	// Cutoff is the cutoff of the run a batch value came from (the slot's cutoff part); zero when the
	// store holds none, and for streaming versions.
	Cutoff time.Time
	// Days are the UTC days (yyyymmdd) a streaming value was summed over, oldest first.
	Days []string
}

// Rows are results by entity id, then by ref.
type Rows map[string]map[string]Result

// Reader reads one catalog's versions from one store.
type Reader struct {
	store Store
	cat   *catalog.Catalog
	now   func() time.Time
}

// Option configures a Reader.
type Option func(*Reader)

// WithClock sets the reader's clock (the UTC day of streaming windows). The default is the house
// clock (Now: FEATURELY_NOW when set, else the system clock).
func WithClock(now func() time.Time) Option {
	return func(r *Reader) { r.now = now }
}

// New is a reader of a catalog's served versions. It checks every served version's locked slot
// against the encoder and every streaming version's window and aggregation, and refuses the
// catalog on the first kind of problem.
func New(store Store, cat *catalog.Catalog, opts ...Option) (*Reader, error) {
	r := &Reader{store: store, cat: cat, now: Now}
	for _, o := range opts {
		o(r)
	}
	var mismatches []SlotMismatch
	var unsupported []string
	for _, ref := range cat.Refs() {
		v, _ := cat.Version(ref)
		if !v.Served() {
			continue
		}
		built, ok := keys.SlotOf(v.SlotRequest())
		if !ok || !built.Equal(v.Slot) {
			mismatches = append(mismatches, SlotMismatch{Ref: ref, Locked: v.Slot, Encoder: built})
		}
		if v.Mode == "streaming" {
			if _, ok := Aggregations[v.Aggregation]; !ok {
				unsupported = append(unsupported, fmt.Sprintf("%s: aggregation %q", ref, v.Aggregation))
			}
			if _, err := v.WindowDays(); err != nil {
				unsupported = append(unsupported, err.Error())
			}
		}
	}
	if len(mismatches) > 0 {
		return nil, &SlotError{Mismatches: mismatches}
	}
	if len(unsupported) > 0 {
		return nil, fmt.Errorf("%w: %s", ErrUnsupported, strings.Join(unsupported, "; "))
	}
	return r, nil
}

// Catalog is the reader's catalog.
func (r *Reader) Catalog() *catalog.Catalog { return r.cat }

// CheckKeyFormat compares the store's recorded key format (fl:_sys:key_format, written by
// featctl's deploy) with keys.KeyFormat. A store without the record is taken as this format, as
// the Python store takes it. Services call it at start and after a deploy notice.
func (r *Reader) CheckKeyFormat(ctx context.Context) error {
	raw, ok, err := r.store.Get(ctx, keys.StateKey("key_format"))
	if err != nil {
		return err
	}
	if ok && strings.TrimSpace(string(raw)) != fmt.Sprint(keys.KeyFormat) {
		return fmt.Errorf("%w: the store's keys are format %s, featread's are %d", ErrKeyFormat, raw, keys.KeyFormat)
	}
	return nil
}

// Get reads refs for entity ids. Every ref must be in the catalog and served online.
func (r *Reader) Get(ctx context.Context, ids []string, refs []string) (Rows, error) {
	versions := make([]*catalog.Version, len(refs))
	for i, ref := range refs {
		v, err := r.cat.Version(ref)
		if err != nil {
			return nil, err
		}
		if !v.Served() {
			return nil, fmt.Errorf("%s: %w", ref, ErrNotServed)
		}
		versions[i] = v
	}
	out := make(Rows, len(ids))
	for _, id := range ids {
		out[id] = map[string]Result{}
	}
	var batch, streaming []*catalog.Version
	for _, v := range versions {
		if v.Mode == "streaming" {
			streaming = append(streaming, v)
		} else {
			batch = append(batch, v)
		}
	}
	if err := r.readBatch(ctx, ids, batch, out); err != nil {
		return nil, err
	}
	if err := r.readStreaming(ctx, ids, streaming, out); err != nil {
		return nil, err
	}
	return out, nil
}

// One HMGET per entity and key, every field the batch versions need from that key in it.
type hashPlan struct {
	reads []HashRead
	index map[[2]string]int // (entity, key) -> reads index
}

func (p *hashPlan) field(entity, key, field string) (int, int) {
	i, ok := p.index[[2]string{entity, key}]
	if !ok {
		i = len(p.reads)
		p.index[[2]string{entity, key}] = i
		p.reads = append(p.reads, HashRead{Key: key})
	}
	for j, f := range p.reads[i].Fields {
		if f == field {
			return i, j
		}
	}
	p.reads[i].Fields = append(p.reads[i].Fields, field)
	return i, len(p.reads[i].Fields) - 1
}

func (r *Reader) readBatch(ctx context.Context, ids []string, versions []*catalog.Version, out Rows) error {
	if len(versions) == 0 || len(ids) == 0 {
		return nil
	}
	plan := &hashPlan{index: map[[2]string]int{}}
	type at struct{ read, field int }
	type spot struct{ value, cutoff at }
	spots := make(map[[2]string]spot)
	for _, id := range ids {
		for _, v := range versions {
			vk, vf := v.Slot[keys.PartValue].Fill(id, "", "")
			ck, cf := v.Slot[keys.PartCutoff].Fill(id, "", "")
			vi, vj := plan.field(id, vk, vf)
			ci, cj := plan.field(id, ck, cf)
			spots[[2]string{id, v.Ref}] = spot{at{vi, vj}, at{ci, cj}}
		}
	}
	got, err := r.store.HMGet(ctx, plan.reads)
	if err != nil {
		return err
	}
	for _, id := range ids {
		for _, v := range versions {
			s := spots[[2]string{id, v.Ref}]
			raw := got[s.value.read][s.value.field]
			value, err := codec.Decode(raw)
			if err != nil {
				vk, vf := v.Slot[keys.PartValue].Fill(id, "", "")
				return fmt.Errorf("%s of %s (%s %s): %w", v.Ref, id, vk, vf, err)
			}
			res := Result{Ref: v.Ref, Value: value, Present: !value.IsMissing(), Policy: v.Policy}
			if cut := got[s.cutoff.read][s.cutoff.field]; cut != nil {
				c, err := codec.Decode(cut)
				if err == nil && (c.Tag == codec.TagInt) {
					res.Cutoff = time.UnixMilli(c.Int).UTC()
				}
			}
			out[id][v.Ref] = res
		}
	}
	return nil
}

// WindowDays are the UTC days (yyyymmdd) of a window of n whole days ending on now's day, oldest
// first (docs/runbooks/streaming.md: whole UTC days up to the house clock).
func WindowDays(now time.Time, n int) []string {
	today := now.UTC().Truncate(24 * time.Hour)
	days := make([]string, n)
	for i := 0; i < n; i++ {
		days[n-1-i] = today.AddDate(0, 0, -i).Format("20060102")
	}
	return days
}

func (r *Reader) readStreaming(ctx context.Context, ids []string, versions []*catalog.Version, out Rows) error {
	if len(versions) == 0 || len(ids) == 0 {
		return nil
	}
	now := r.now()
	type plan struct {
		v      *catalog.Version
		days   []string
		inputs []string // per field, the input it counts
	}
	var reads []HashRead
	var plans []plan
	var owners []string
	for _, v := range versions {
		n, _ := v.WindowDays()
		p := plan{v: v, days: WindowDays(now, n)}
		for range p.days {
			p.inputs = append(p.inputs, v.Inputs...)
		}
		for _, id := range ids {
			var key string
			var fields []string
			for _, day := range p.days {
				for _, input := range v.Inputs {
					k, f := v.Slot[keys.PartCounters].Fill(id, day, input)
					key = k
					fields = append(fields, f)
				}
			}
			reads = append(reads, HashRead{Key: key, Fields: fields})
			plans = append(plans, p)
			owners = append(owners, id)
		}
	}
	got, err := r.store.HMGet(ctx, reads)
	if err != nil {
		return err
	}
	for i, row := range got {
		p, id := plans[i], owners[i]
		totals := map[string]int64{}
		present := false
		for j, raw := range row {
			if raw == nil {
				continue
			}
			n, err := codec.ParseCounter(raw)
			if err != nil {
				return fmt.Errorf("%s of %s: counter %s %s: %w", p.v.Ref, id, reads[i].Key, reads[i].Fields[j], err)
			}
			totals[p.inputs[j]] += n
			present = true
		}
		value := Aggregations[p.v.Aggregation](totals, p.v.Inputs)
		out[id][p.v.Ref] = Result{Ref: p.v.Ref, Value: value, Present: present, Policy: p.v.Policy,
			Days: append([]string(nil), p.days...)}
	}
	return nil
}

// Entities are the ids with keys in a view, values or counters, sorted (the SDK's entities()).
func (r *Reader) Entities(ctx context.Context, view string) ([]string, error) {
	return Entities(ctx, r.store, view)
}

// Entities are the ids with keys in a view in a store, sorted.
func Entities(ctx context.Context, store Store, view string) ([]string, error) {
	found := map[string]bool{}
	for _, pattern := range keys.ViewPatterns(view) {
		err := store.Scan(ctx, pattern, func(key string) error {
			d, ok := keys.DecodeKey(key)
			if ok && d.View == view && d.Entity != "" {
				found[d.Entity] = true
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	return sortedKeys(found), nil
}

// EntityKeys are the keys of a view that belong to an entity: DecodeKey reads the entity from the
// key and the encoder builds that very key back (keys.Build). Found by SCAN with the id
// glob-escaped (keys.EntityPatterns), so ids holding * ? [ ] or \ match only themselves.
func EntityKeys(ctx context.Context, store Store, view, entity string) ([]string, error) {
	found := map[string]bool{}
	for _, pattern := range keys.EntityPatterns(view, entity) {
		err := store.Scan(ctx, pattern, func(key string) error {
			d, ok := keys.DecodeKey(key)
			if !ok || d.View != view || d.Entity != entity {
				return nil
			}
			if built, ok := keys.Build(d); ok && built == key {
				found[key] = true
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	return sortedKeys(found), nil
}

func sortedKeys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}
