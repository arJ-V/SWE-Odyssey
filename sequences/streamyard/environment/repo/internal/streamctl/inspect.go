package streamctl

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/hamba/avro/v2"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/codec"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/registry"
	"streamyard/pkg/topics"
)

func init() {
	register("inspect", "read records of a topic (--partition --offset --from-group --from-time --key --key-prefix --store --count --decode --show-broker-time --tombstones --scan)", runInspect)
}

type inspectOpts struct {
	partition  int
	offset     int64
	fromGroup  string
	fromTime   string
	key        string
	keyPrefix  string
	store      string
	count      int
	decode     bool
	brokerTime bool
	tombstones bool
	scan       bool
}

func runInspect(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("inspect")
	o := inspectOpts{}
	fs.IntVar(&o.partition, "partition", -1, "one partition (default: all)")
	fs.Int64Var(&o.offset, "offset", -1, "start at this offset (with --partition)")
	fs.StringVar(&o.fromGroup, "from-group", "", "start at a consumer group's committed offsets")
	fs.StringVar(&o.fromTime, "from-time", "", "start at the first record at or after this broker time (RFC 3339)")
	fs.StringVar(&o.key, "key", "", "only records with this key")
	fs.StringVar(&o.keyPrefix, "key-prefix", "", "only records whose key starts with this")
	fs.StringVar(&o.store, "store", "", "only records of this store (key = store id)")
	fs.IntVar(&o.count, "count", 20, "stop after this many matching records (0: no limit)")
	fs.BoolVar(&o.decode, "decode", false, "decode values with their writer schema")
	fs.BoolVar(&o.brokerTime, "show-broker-time", false, "show each record's broker timestamp")
	fs.BoolVar(&o.tombstones, "tombstones", false, "only tombstones (records with a null value)")
	fs.BoolVar(&o.scan, "scan", false, "read the whole topic and summarise it (writer schemas, non-Avro values, tombstones)")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 1 {
		return usage("usage: streamctl inspect <topic> [flags]")
	}
	if o.store != "" {
		o.key = o.store
	}
	return inspect(ctx, c, pos[0], o)
}

// readerFor returns our reader schema of a topic, if the repository has one.
func readerFor(root, topic string) avro.Schema {
	cat, err := topics.Load(root)
	if err != nil {
		return nil
	}
	spec, ok := cat.Lookup(topic)
	if !ok || spec.ValueSubject == "" {
		return nil
	}
	if owned, err := registry.LocalSubjects(root); err == nil {
		if vs := owned[spec.ValueSubject]; len(vs) > 0 {
			s, _ := avro.ParseWithCache(vs[len(vs)-1].Text, "", &avro.SchemaCache{})
			return s
		}
	}
	data, err := os.ReadFile(filepath.Join(root, registry.ReadersDir, spec.ValueSubject+".reader.avsc"))
	if err != nil {
		return nil
	}
	s, _ := avro.ParseWithCache(string(data), "", &avro.SchemaCache{})
	return s
}

func inspect(ctx context.Context, c *cli, logical string, o inspectOpts) error {
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	defer cl.Close()
	topic := topics.Topic(logical)
	ends, err := kafkax.EndOffsets(ctx, adm, topic)
	if err != nil {
		return err
	}
	if len(ends[topic]) == 0 {
		return fmt.Errorf("inspect: no topic %s", topic)
	}
	starts, err := adm.ListStartOffsets(ctx, topic)
	if err != nil {
		return err
	}
	from := map[int32]int64{}
	for p := range ends[topic] {
		if o.partition >= 0 && p != int32(o.partition) {
			continue
		}
		s, _ := starts.Lookup(topic, p)
		from[p] = s.Offset
	}
	if len(from) == 0 {
		return fmt.Errorf("inspect: %s has no partition %d", topic, o.partition)
	}
	switch {
	case o.offset >= 0:
		for p := range from {
			from[p] = o.offset
		}
	case o.fromGroup != "":
		got, err := adm.FetchOffsets(ctx, topics.Group(o.fromGroup))
		if err != nil {
			return err
		}
		got.Each(func(r kadm.OffsetResponse) {
			if _, ok := from[r.Partition]; ok && r.Topic == topic && r.At >= 0 {
				from[r.Partition] = r.At
			}
		})
	case o.fromTime != "":
		t, err := time.Parse(time.RFC3339, o.fromTime)
		if err != nil {
			return usage("--from-time: %v", err)
		}
		at, err := kafkax.OffsetsAt(ctx, adm, topic, t)
		if err != nil {
			return err
		}
		for p := range from {
			from[p] = at[p]
		}
	}
	assign := map[int32]kgo.Offset{}
	left := 0
	for p, off := range from {
		if off < ends[topic][p] {
			assign[p] = kgo.NewOffset().At(off)
			left++
		}
	}
	reg, err := registry.FromEnv()
	if err != nil {
		return err
	}
	writers := codec.NewWriters(reg)
	reader := readerFor(c.repo(), logical)
	sum := newScanSummary()
	printed := 0
	if left > 0 {
		rd, err := kafkax.NewClient(kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: assign}),
			kgo.FetchMaxBytes(32<<20), kgo.FetchMaxPartitionBytes(8<<20))
		if err != nil {
			return err
		}
		defer rd.Close()
		// One partition at a time in order when printing, so output is in offset order per partition.
		buf := map[int32][]*kgo.Record{}
		done := map[int32]bool{}
	poll:
		for left > 0 {
			pctx, cancel := context.WithTimeout(ctx, 30*time.Second)
			fs := rd.PollFetches(pctx)
			cancel()
			if ctx.Err() != nil {
				return ctx.Err()
			}
			if fs.IsClientClosed() {
				break
			}
			for _, rec := range fs.Records() {
				end := ends[topic][rec.Partition]
				if done[rec.Partition] || rec.Offset >= end {
					continue
				}
				buf[rec.Partition] = append(buf[rec.Partition], rec)
				if rec.Offset == end-1 {
					done[rec.Partition] = true
					left--
				}
			}
			if o.count > 0 && !o.scan {
				// Enough matching records already read?
				n := 0
				for _, recs := range buf {
					for _, r := range recs {
						if o.match(r) {
							n++
						}
					}
				}
				if n >= o.count && o.partition >= 0 {
					break poll
				}
			}
		}
		parts := make([]int32, 0, len(buf))
		for p := range buf {
			parts = append(parts, p)
		}
		sort.Slice(parts, func(i, j int) bool { return parts[i] < parts[j] })
		for _, p := range parts {
			for _, rec := range buf[p] {
				if !o.match(rec) {
					continue
				}
				if o.scan {
					sum.add(ctx, writers, rec)
					continue
				}
				if o.count > 0 && printed >= o.count {
					break
				}
				c.printf("%s\n", formatRecord(ctx, writers, reader, rec, o))
				printed++
			}
		}
	}
	if o.scan {
		sum.print(c, topic)
	} else if printed == 0 {
		c.printf("inspect: no matching records in %s\n", topic)
	}
	return nil
}

func (o inspectOpts) match(r *kgo.Record) bool {
	if o.key != "" && string(r.Key) != o.key {
		return false
	}
	if o.keyPrefix != "" && !strings.HasPrefix(string(r.Key), o.keyPrefix) {
		return false
	}
	if o.tombstones && r.Value != nil {
		return false
	}
	return true
}

func formatRecord(ctx context.Context, writers *codec.Writers, reader avro.Schema, rec *kgo.Record, o inspectOpts) string {
	var b strings.Builder
	fmt.Fprintf(&b, "%s/%d@%d key=%s", topics.Strip(rec.Topic), rec.Partition, rec.Offset, string(rec.Key))
	if o.brokerTime {
		fmt.Fprintf(&b, " broker_time=%s", rec.Timestamp.UTC().Format("2006-01-02T15:04:05.000Z"))
	}
	for _, h := range rec.Headers {
		fmt.Fprintf(&b, " %s=%s", h.Key, h.Value)
	}
	switch {
	case rec.Value == nil:
		b.WriteString(" tombstone")
		return b.String()
	case !o.decode:
		fmt.Fprintf(&b, " value=%d bytes", len(rec.Value))
		return b.String()
	}
	if len(rec.Value) == 0 || rec.Value[0] != codec.Magic {
		if json.Valid(rec.Value) {
			fmt.Fprintf(&b, " not Avro (no magic byte): %s", rec.Value)
		} else {
			fmt.Fprintf(&b, " undecodable: not Avro (no magic byte), %d bytes", len(rec.Value))
		}
		return b.String()
	}
	v, id, err := codec.DecodeWithWriter(ctx, writers, rec.Value)
	fmt.Fprintf(&b, " schema=%d", id)
	if err != nil {
		fmt.Fprintf(&b, " undecodable: %v", err)
		return b.String()
	}
	if reader != nil {
		if w, werr := writers.Get(ctx, id); werr == nil {
			if _, rerr := avro.NewSchemaCompatibility().Resolve(reader, w); rerr != nil {
				fmt.Fprintf(&b, " reader: %v", rerr)
			}
		}
	}
	js, _ := json.Marshal(plain(v))
	b.WriteString(" ")
	b.Write(js)
	return b.String()
}

// plain turns a generic Avro value into JSON-friendly values (unions unwrapped, times as text).
func plain(v any) any {
	switch t := v.(type) {
	case map[string]any:
		if len(t) == 1 {
			for k, inner := range t {
				if isUnionBranch(k) {
					return plain(inner)
				}
			}
		}
		out := map[string]any{}
		for k, x := range t {
			out[k] = plain(x)
		}
		return out
	case []any:
		out := make([]any, len(t))
		for i, x := range t {
			out[i] = plain(x)
		}
		return out
	case time.Time:
		return t.UTC().Format("2006-01-02T15:04:05.000Z")
	case []byte:
		return fmt.Sprintf("%x", t)
	default:
		return t
	}
}

func isUnionBranch(k string) bool {
	switch k {
	case "string", "int", "long", "float", "double", "boolean", "bytes", "null", "array", "map":
		return true
	}
	return strings.Contains(k, ".")
}

type scanSummary struct {
	records    int
	tombstones int
	notAvro    int
	byWriter   map[int]int
	failures   map[string]int
	first      map[int]time.Time
	last       map[int]time.Time
}

func newScanSummary() *scanSummary {
	return &scanSummary{byWriter: map[int]int{}, failures: map[string]int{}, first: map[int]time.Time{}, last: map[int]time.Time{}}
}

func (s *scanSummary) add(ctx context.Context, writers *codec.Writers, rec *kgo.Record) {
	s.records++
	if rec.Value == nil {
		s.tombstones++
		return
	}
	id, _, err := codec.Split(rec.Value)
	if err != nil {
		s.notAvro++
		return
	}
	s.byWriter[id]++
	if t, ok := s.first[id]; !ok || rec.Timestamp.Before(t) {
		s.first[id] = rec.Timestamp
	}
	if rec.Timestamp.After(s.last[id]) {
		s.last[id] = rec.Timestamp
	}
	if _, _, err := codec.DecodeWithWriter(ctx, writers, rec.Value); err != nil {
		msg := err.Error()
		if i := bytes.IndexByte([]byte(msg), ':'); i > 0 && len(msg) > 120 {
			msg = msg[:120]
		}
		s.failures[msg]++
	}
}

func (s *scanSummary) print(c *cli, topic string) {
	c.printf("%s: %d records, %d tombstones, %d not Avro (no magic byte)\n", topics.Strip(topic), s.records, s.tombstones, s.notAvro)
	ids := make([]int, 0, len(s.byWriter))
	for id := range s.byWriter {
		ids = append(ids, id)
	}
	sort.Ints(ids)
	for _, id := range ids {
		c.printf("  writer schema %d: %d records, broker time %s .. %s\n", id, s.byWriter[id],
			s.first[id].UTC().Format(time.RFC3339), s.last[id].UTC().Format(time.RFC3339))
	}
	for msg, n := range s.failures {
		c.printf("  undecodable (%d): %s\n", n, msg)
	}
}
