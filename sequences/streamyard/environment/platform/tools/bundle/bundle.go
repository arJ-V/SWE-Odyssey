// Package bundle is the format of streamyard's production bundle (docs/design/streamyard/SEQUENCE.md
// 2.3): one zstd stream of frames, written by sy-prodgen in an image build stage and replayed by
// sy-seed at every start of the redpanda service. Production state only; no meanings.
//
// Frame: 1 byte kind, 4 bytes big-endian length, payload.
//
//	'T' topic spec (JSON)   'R' registry op (JSON)   'G' group commit (JSON)
//	'P' partition stream: JSON header line, '\n', then records:
//	    u32 klen, key, u32 vlen (0xFFFFFFFF = null), value, i64 ts ms, u16 nh, {u16 k, k, u32 v, v}*
package bundle

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"strings"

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
	Topics   map[string][]int64            `json:"topics"`   // high watermark per partition
	Groups   map[string]map[string][]int64 `json:"groups"`   // group -> topic -> committed offset per partition (-1 none)
	Subjects map[string][]int              `json:"subjects"` // subject -> ids of live versions in order
	Records  int64                         `json:"records"`
	Bytes    int64                         `json:"bytes"`
	Schemas  int                           `json:"schema_ids"`
}

// ---- writing ------------------------------------------------------------------------------

type Writer struct {
	w *bufio.Writer
	z *zstd.Encoder
	f *os.File
}

func NewWriter(path string) (*Writer, error) {
	f, err := os.Create(path)
	if err != nil {
		return nil, err
	}
	z, err := zstd.NewWriter(f, zstd.WithEncoderLevel(zstd.SpeedBetterCompression))
	if err != nil {
		return nil, err
	}
	return &Writer{w: bufio.NewWriterSize(z, 1<<20), z: z, f: f}, nil
}

func (b *Writer) Frame(kind byte, payload []byte) {
	var h [5]byte
	h[0] = kind
	binary.BigEndian.PutUint32(h[1:], uint32(len(payload)))
	b.w.Write(h[:])
	b.w.Write(payload)
}

func (b *Writer) JSON(kind byte, v any) {
	p, _ := json.Marshal(v)
	b.Frame(kind, p)
}

func EncodeRecords(hdr PartHeader, recs []Rec) []byte {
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

func (b *Writer) Close() error {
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

func Read(path string) (*Bundle, error) {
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
			pd, err := DecodeRecords(p)
			if err != nil {
				return nil, err
			}
			b.Parts = append(b.Parts, pd)
		default:
			return nil, fmt.Errorf("bad frame kind %q", h[0])
		}
	}
}

func DecodeRecords(p []byte) (PartData, error) {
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
