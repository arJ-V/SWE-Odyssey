// The production bundle of the streamyard probe stack (SEQUENCE.md 2.3): one zstd stream of
// frames, written by `syp gen` at image build and replayed by `syp apply` at every start of
// redpanda. Synthetic content at the design's sizes; no meanings.
//
// Frame: 1 byte kind, 4 bytes big-endian length, payload.
//   'T' topic spec (JSON)   'R' registry op (JSON)   'G' group commit (JSON)
//   'P' partition stream: JSON header line, '\n', then records:
//       u32 klen, key, u32 vlen (0xFFFFFFFF = null), value, i64 ts ms, u16 nh, {u16 k, k, u32 v, v}*
package main

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"math/rand/v2"
	"os"
	"strings"
	"time"

	"github.com/klauspost/compress/zstd"
)

type TopicSpec struct {
	Name       string            `json:"name"`
	Partitions int32             `json:"partitions"`
	Configs    map[string]string `json:"configs"`
}

type RegOp struct {
	Op      string `json:"op"` // register | config | softdelete
	Subject string `json:"subject"`
	Schema  string `json:"schema,omitempty"`
	ID      int    `json:"id,omitempty"`      // expected id of a register
	Version int    `json:"version,omitempty"` // softdelete
	Compat  string `json:"compat,omitempty"`
}

type GroupCommit struct {
	Group    string `json:"group"`
	Topic    string `json:"topic"`
	Part     int32  `json:"partition"`
	Offset   int64  `json:"offset"`
	Metadata string `json:"metadata"`
}

type PartHeader struct {
	Topic string `json:"topic"`
	Part  int32  `json:"partition"`
	Count int64  `json:"count"`
}

type Header struct{ K, V string }

type Rec struct {
	Key     []byte
	Value   []byte // nil = tombstone
	TS      int64
	Headers []Header
}

type Manifest struct {
	Topics   map[string][]int64          `json:"topics"` // high watermark per partition
	Groups   map[string]map[string][]int64 `json:"groups"` // group -> topic -> committed offset per partition (-1 none)
	Subjects map[string][]int            `json:"subjects"` // subject -> ids of live versions in order
	Records  int64                       `json:"records"`
	Bytes    int64                       `json:"bytes"`
	Schemas  int                         `json:"schema_ids"`
}

// ---- writing ------------------------------------------------------------------------------

type bundleWriter struct {
	w *bufio.Writer
	z *zstd.Encoder
	f *os.File
}

func newBundleWriter(path string) (*bundleWriter, error) {
	f, err := os.Create(path)
	if err != nil {
		return nil, err
	}
	z, err := zstd.NewWriter(f, zstd.WithEncoderLevel(zstd.SpeedBetterCompression))
	if err != nil {
		return nil, err
	}
	return &bundleWriter{w: bufio.NewWriterSize(z, 1<<20), z: z, f: f}, nil
}

func (b *bundleWriter) frame(kind byte, payload []byte) {
	var h [5]byte
	h[0] = kind
	binary.BigEndian.PutUint32(h[1:], uint32(len(payload)))
	b.w.Write(h[:])
	b.w.Write(payload)
}

func (b *bundleWriter) json(kind byte, v any) {
	p, _ := json.Marshal(v)
	b.frame(kind, p)
}

func encodeRecords(hdr PartHeader, recs []Rec) []byte {
	p, _ := json.Marshal(hdr)
	buf := append(p, '\n')
	u32 := func(n uint32) { buf = binary.BigEndian.AppendUint32(buf, n) }
	for _, r := range recs {
		u32(uint32(len(r.Key)))
		buf = append(buf, r.Key...)
		if r.Value == nil {
			u32(0xFFFFFFFF)
		} else {
			u32(uint32(len(r.Value)))
			buf = append(buf, r.Value...)
		}
		buf = binary.BigEndian.AppendUint64(buf, uint64(r.TS))
		buf = binary.BigEndian.AppendUint16(buf, uint16(len(r.Headers)))
		for _, h := range r.Headers {
			buf = binary.BigEndian.AppendUint16(buf, uint16(len(h.K)))
			buf = append(buf, h.K...)
			u32(uint32(len(h.V)))
			buf = append(buf, h.V...)
		}
	}
	return buf
}

func (b *bundleWriter) close() error {
	if err := b.w.Flush(); err != nil {
		return err
	}
	if err := b.z.Close(); err != nil {
		return err
	}
	return b.f.Close()
}

// ---- reading ------------------------------------------------------------------------------

type Bundle struct {
	Topics   []TopicSpec
	Registry []RegOp
	Parts    []PartData
	Groups   []GroupCommit
}

type PartData struct {
	Hdr  PartHeader
	Recs []Rec
}

func readBundle(path string) (*Bundle, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	z, err := zstd.NewReader(f, zstd.WithDecoderConcurrency(4))
	if err != nil {
		return nil, err
	}
	defer z.Close()
	r := bufio.NewReaderSize(z, 1<<20)
	b := &Bundle{}
	var h [5]byte
	for {
		if _, err := io.ReadFull(r, h[:]); err == io.EOF {
			return b, nil
		} else if err != nil {
			return nil, err
		}
		p := make([]byte, binary.BigEndian.Uint32(h[1:]))
		if _, err := io.ReadFull(r, p); err != nil {
			return nil, err
		}
		switch h[0] {
		case 'T':
			var t TopicSpec
			json.Unmarshal(p, &t)
			b.Topics = append(b.Topics, t)
		case 'R':
			var o RegOp
			json.Unmarshal(p, &o)
			b.Registry = append(b.Registry, o)
		case 'G':
			var g GroupCommit
			json.Unmarshal(p, &g)
			b.Groups = append(b.Groups, g)
		case 'P':
			pd, err := decodeRecords(p)
			if err != nil {
				return nil, err
			}
			b.Parts = append(b.Parts, pd)
		default:
			return nil, fmt.Errorf("bad frame kind %q", h[0])
		}
	}
}

func decodeRecords(p []byte) (PartData, error) {
	nl := strings.IndexByte(string(p[:min(len(p), 512)]), '\n')
	var pd PartData
	if err := json.Unmarshal(p[:nl], &pd.Hdr); err != nil {
		return pd, err
	}
	p = p[nl+1:]
	u32 := func() uint32 { v := binary.BigEndian.Uint32(p); p = p[4:]; return v }
	pd.Recs = make([]Rec, 0, pd.Hdr.Count)
	for i := int64(0); i < pd.Hdr.Count; i++ {
		var r Rec
		n := u32()
		r.Key, p = p[:n], p[n:]
		if n = u32(); n != 0xFFFFFFFF {
			r.Value, p = p[:n], p[n:]
		}
		r.TS = int64(binary.BigEndian.Uint64(p))
		p = p[8:]
		nh := binary.BigEndian.Uint16(p)
		p = p[2:]
		for j := 0; j < int(nh); j++ {
			kl := binary.BigEndian.Uint16(p)
			k := string(p[2 : 2+kl])
			p = p[2+kl:]
			vl := u32()
			r.Headers = append(r.Headers, Header{k, string(p[:vl])})
			p = p[vl:]
		}
		pd.Recs = append(pd.Recs, r)
	}
	return pd, nil
}

// ---- the synthetic production -------------------------------------------------------------

var words = strings.Fields(`order line sku store kiosk web app pos cart promo refund payment card cash
lisbon porto leeds lyon ghent austin denver eur gbp usd pending paid shipped cancelled returned
parcel pallet courier partner warehouse w01 w02 w03 w11 bike scooter helmet lock pump tube tyre
saddle light bell basket rack chain pedal brake gear crank stem fork frame wheel spoke valve`)

func text(rng *rand.Rand, n int) string {
	var sb strings.Builder
	for sb.Len() < n {
		sb.WriteString(words[rng.IntN(len(words))])
		sb.WriteByte(' ')
		if rng.IntN(5) == 0 {
			fmt.Fprintf(&sb, "%d ", rng.IntN(100000))
		}
	}
	return sb.String()[:n]
}

// An Avro-like body behind the Confluent wire-format header (magic 0, 4-byte schema id).
func wire(id int, body []byte) []byte {
	out := make([]byte, 5, 5+len(body))
	binary.BigEndian.PutUint32(out[1:], uint32(id))
	return append(out, body...)
}

type subjectPlan struct {
	name     string
	versions int
	compat   string // "" = registry default
}

// 14 subjects, 46 versions (SEQUENCE.md 2.3, sizes).
var subjects = []subjectPlan{
	{"orders.v2-value", 6, "FULL"}, {"refunds.v1-value", 3, "FULL"}, {"payments.v1-value", 4, "FULL"},
	{"shipments.v1-value", 5, "BACKWARD"}, {"inventory.state-value", 3, "BACKWARD"}, {"orders.v2-key", 1, "FULL"},
	{"search.products-value", 4, ""}, {"search.queries-value", 3, ""}, {"marketing.campaigns-value", 4, ""},
	{"marketing.clicks-value", 3, ""}, {"loyalty.points-value", 4, ""}, {"loyalty.tiers-value", 2, ""},
	{"wms.pallets-value", 2, "BACKWARD"}, {"stock.adjustments-value", 2, ""},
}

// Version v of a subject: a record with v optional fields beyond the base (FULL-compatible chain).
func avroSchema(subject string, v int) string {
	name := strings.NewReplacer(".", "_", "-", "_").Replace(subject)
	fields := []string{`{"name":"id","type":"string"}`, `{"name":"occurred_at","type":{"type":"long","logicalType":"timestamp-millis"}}`,
		`{"name":"status","type":{"type":"enum","name":"` + name + `_status","symbols":["PENDING","PAID","SHIPPED","CANCELLED"],"default":"PENDING"}}`}
	for i := 2; i <= v; i++ {
		fields = append(fields, fmt.Sprintf(`{"name":"f%d","type":["null","string"],"default":null}`, i))
	}
	return `{"type":"record","name":"` + name + `","namespace":"com.example.sy","fields":[` + strings.Join(fields, ",") + `]}`
}

type topicPlan struct {
	name    string
	parts   int32
	records int
	size    int
	subject string // "" = JSON values
	compact bool
	dlq     bool
}

var topicPlans = []topicPlan{
	{"orders.v2", 6, 290000, 475, "orders.v2-value", false, false},
	{"orders.json", 3, 41000, 300, "", false, false},
	{"refunds.v1", 3, 18000, 200, "refunds.v1-value", false, false},
	{"payments.v1", 6, 260000, 265, "payments.v1-value", false, false},
	{"shipments.v1", 8, 61000, 250, "shipments.v1-value", false, false},
	{"inventory.state", 12, 9000, 120, "inventory.state-value", true, false},
	{"dlq.orders-sink", 1, 18, 400, "", false, true},
	{"dlq.payments-sink", 1, 25, 250, "", false, true},
	{"dlq.orders-json-sink", 1, 9, 300, "", false, true},
}

var groupPlans = []struct {
	group  string
	topics []string
	behind int64 // records behind the high watermark on partition 0 (a stall)
}{
	{"orders-sink", []string{"orders.v2"}, 608}, {"orders-json-sink", []string{"orders.json"}, 0},
	{"store-daily", []string{"orders.v2", "orders.json"}, 40}, {"refunds-sink", []string{"refunds.v1"}, 0},
	{"payments-sink", []string{"payments.v1"}, 0}, {"audit-indexer", []string{"dlq.orders-sink", "dlq.payments-sink", "dlq.orders-json-sink"}, 0},
	{"search-indexer", []string{"orders.v2"}, 12}, {"marketing-attrib", []string{"orders.v2"}, 3000},
	{"finance-recon", []string{"payments.v1"}, 0}, {"stock-service", []string{"inventory.state"}, 0},
	{"loyalty-accrual", []string{"orders.v2"}, 0}, {"wms-internal", []string{"shipments.v1"}, 0},
}

func generate(out, manifestPath string) error {
	rng := rand.New(rand.NewPCG(20261130, 6))
	b, err := newBundleWriter(out)
	if err != nil {
		return err
	}
	m := Manifest{Topics: map[string][]int64{}, Groups: map[string]map[string][]int64{}, Subjects: map[string][]int{}}

	// Topics: retention off, segments that never roll during a trial (P9).
	for _, t := range topicPlans {
		cfg := map[string]string{"retention.ms": "-1", "retention.bytes": "-1", "segment.bytes": "1073741824",
			"segment.ms": "2592000000"}
		if t.compact {
			cfg["cleanup.policy"] = "compact"
		}
		b.json('T', TopicSpec{t.name, t.parts, cfg})
	}

	// Registry: versions interleaved across subjects in "production" order; ids 1..N (P6).
	latestID := map[string]int{}
	next, done := 1, map[string]int{}
	for remaining := 46; remaining > 0; {
		for _, s := range subjects {
			if done[s.name] >= s.versions || rng.IntN(3) == 0 {
				continue
			}
			done[s.name]++
			b.json('R', RegOp{Op: "register", Subject: s.name, Schema: avroSchema(s.name, done[s.name]), ID: next})
			m.Subjects[s.name] = append(m.Subjects[s.name], next)
			latestID[s.name] = next
			next++
			remaining--
			if done[s.name] == 1 && s.compat != "" {
				b.json('R', RegOp{Op: "config", Subject: s.name, Compat: s.compat})
			}
		}
	}
	// One soft delete of a non-latest version of another team's subject.
	b.json('R', RegOp{Op: "softdelete", Subject: "marketing.clicks-value", Version: 2})
	m.Subjects["marketing.clicks-value"] = append(m.Subjects["marketing.clicks-value"][:1], m.Subjects["marketing.clicks-value"][2:]...)
	m.Schemas = next - 1

	start := time.Date(2026, 10, 1, 0, 0, 0, 0, time.UTC).UnixMilli()
	end := time.Date(2026, 11, 30, 6, 0, 0, 0, time.UTC).UnixMilli()
	for _, t := range topicPlans {
		hwm := make([]int64, t.parts)
		per := t.records / int(t.parts)
		for p := int32(0); p < t.parts; p++ {
			n := per
			if int(p) < t.records%int(t.parts) {
				n++
			}
			recs := make([]Rec, n)
			for i := range recs {
				ts := start + (end-start)*int64(i)/int64(n) + rng.Int64N(60000)
				var key []byte
				if t.compact {
					key = fmt.Appendf(nil, "W%02d:SKU-%05d", rng.IntN(12), rng.IntN(4000))
				} else {
					key = fmt.Appendf(nil, "O-%07d", int(p)*1_000_000+i)
				}
				body := []byte(text(rng, t.size-rng.IntN(t.size/4)))
				var val []byte
				switch {
				case t.compact && rng.IntN(15) == 0:
					val = nil // retained tombstone
				case t.subject != "":
					val = wire(latestID[t.subject]-rng.IntN(2), body)
				case t.dlq:
					val = body
				default:
					val = fmt.Appendf(nil, `{"order_id":%q,"note":%q}`, key, body)
				}
				var hs []Header
				if t.dlq {
					hs = []Header{{"sy-origin-topic", strings.TrimPrefix(t.name, "dlq.")}, {"sy-origin-partition", "0"},
						{"sy-origin-offset", fmt.Sprint(rng.IntN(90000))}, {"sy-reason", "undecodable"},
						{"sy-error", "unexpected EOF"}, {"sy-consumer", "sy-orders"}, {"sy-dead-at", fmt.Sprint(ts)}}
				} else if rng.IntN(4) == 0 {
					hs = []Header{{"traceparent", fmt.Sprintf("00-%032x-%016x-01", rng.Uint64(), rng.Uint64())}}
				}
				recs[i] = Rec{key, val, ts, hs}
				m.Records++
				m.Bytes += int64(len(key) + len(val))
			}
			hwm[p] = int64(n)
			b.frame('P', encodeRecords(PartHeader{t.name, p, int64(n)}, recs))
		}
		m.Topics[t.name] = hwm
	}

	for _, g := range groupPlans {
		m.Groups[g.group] = map[string][]int64{}
		for _, topic := range g.topics {
			hwm := m.Topics[topic]
			offs := make([]int64, len(hwm))
			for p := range hwm {
				offs[p] = hwm[p]
				if p == 0 {
					offs[p] -= g.behind
				}
				b.json('G', GroupCommit{g.group, topic, int32(p), offs[p], "sy-seed"})
			}
			m.Groups[g.group][topic] = offs
		}
	}
	if err := b.close(); err != nil {
		return err
	}
	mf, _ := json.MarshalIndent(m, "", " ")
	return os.WriteFile(manifestPath, mf, 0o644)
}
