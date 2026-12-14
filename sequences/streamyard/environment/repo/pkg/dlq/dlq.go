// Package dlq is the dead-letter path of every consumer (ADR 0003, gate rule H3-dlq-path).
//
// A consumer group G that dead-letters writes to the topic dlq.G (topics.DLQ), which must be listed
// in deploy/dlq.yaml so that sy-audit indexes it (H3-dlq-registry). A letter is the original
// record's key and value bytes, unchanged, with the envelope in headers:
//
//	sy-origin-topic, sy-origin-partition, sy-origin-offset   where the record was
//	sy-reason      invalid | undecodable | late
//	sy-error       what the consumer saw
//	sy-consumer    the service that dead-lettered it
//	sy-dead-at     when (RFC 3339, UTC)
//
// That is envelope v2 (since 2026-09). Envelope v1 letters carry x-origin-topic,
// x-origin-partition, x-origin-offset, x-error and x-consumer and no reason; Parse reads both.
//
// Send produces the letter and waits for the broker's acknowledgement. The runner marks the
// origin offset only after Send returned without error, so a record is never committed past
// before its letter is safe.
package dlq

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"time"

	"gopkg.in/yaml.v3"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/topics"
)

// Reasons.
const (
	ReasonInvalid     = "invalid"
	ReasonUndecodable = "undecodable"
	ReasonLate        = "late"
)

// Envelope v2 headers.
const (
	HeaderOriginTopic     = "sy-origin-topic"
	HeaderOriginPartition = "sy-origin-partition"
	HeaderOriginOffset    = "sy-origin-offset"
	HeaderReason          = "sy-reason"
	HeaderError           = "sy-error"
	HeaderConsumer        = "sy-consumer"
	HeaderDeadAt          = "sy-dead-at"
)

// Envelope v1 headers (read only).
const (
	v1OriginTopic     = "x-origin-topic"
	v1OriginPartition = "x-origin-partition"
	v1OriginOffset    = "x-origin-offset"
	v1Error           = "x-error"
	v1Consumer        = "x-consumer"
)

// ValidReason reports whether a reason is one of the three.
func ValidReason(r string) bool {
	return r == ReasonInvalid || r == ReasonUndecodable || r == ReasonLate
}

// Writer dead-letters records of one consumer group.
type Writer struct {
	cl       *kgo.Client
	group    string
	consumer string
	now      func() time.Time
}

// NewWriter returns the writer of a group (given without namespace) for a service.
func NewWriter(cl *kgo.Client, group, consumer string) *Writer {
	return &Writer{cl: cl, group: group, consumer: consumer, now: time.Now}
}

// Topic is the dead-letter topic this writer produces to.
func (w *Writer) Topic() string { return topics.DLQ(w.group) }

// Group is the consumer group whose letters this writer writes.
func (w *Writer) Group() string { return w.group }

// Send writes a letter for rec and waits until the broker has it.
func (w *Writer) Send(ctx context.Context, rec *kgo.Record, reason string, cause error) error {
	if !ValidReason(reason) {
		return fmt.Errorf("dlq: unknown reason %q", reason)
	}
	msg := ""
	if cause != nil {
		msg = cause.Error()
	}
	if len(msg) > 2000 {
		msg = msg[:2000]
	}
	letter := &kgo.Record{
		Topic: w.Topic(),
		Key:   rec.Key,
		Value: rec.Value,
		Headers: []kgo.RecordHeader{
			{Key: HeaderOriginTopic, Value: []byte(topics.Strip(rec.Topic))},
			{Key: HeaderOriginPartition, Value: []byte(strconv.Itoa(int(rec.Partition)))},
			{Key: HeaderOriginOffset, Value: []byte(strconv.FormatInt(rec.Offset, 10))},
			{Key: HeaderReason, Value: []byte(reason)},
			{Key: HeaderError, Value: []byte(msg)},
			{Key: HeaderConsumer, Value: []byte(w.consumer)},
			{Key: HeaderDeadAt, Value: []byte(w.now().UTC().Format(time.RFC3339Nano))},
		},
	}
	if err := w.cl.ProduceSync(ctx, letter).FirstErr(); err != nil {
		return fmt.Errorf("dlq: dead-lettering %s/%d@%d to %s: %w", rec.Topic, rec.Partition, rec.Offset, letter.Topic, err)
	}
	return nil
}

// Letter is a dead letter as read back.
type Letter struct {
	Topic           string
	Partition       int32
	Offset          int64
	Key             []byte
	Value           []byte
	Envelope        int
	OriginTopic     string
	OriginPartition int32
	OriginOffset    int64
	Reason          string
	Error           string
	Consumer        string
	DeadAt          time.Time
}

// ErrNotALetter is a record on a dead-letter topic with neither envelope.
var ErrNotALetter = errors.New("dlq: record has no envelope headers")

// Parse reads a dead letter of either envelope.
func Parse(rec *kgo.Record) (Letter, error) {
	l := Letter{Topic: rec.Topic, Partition: rec.Partition, Offset: rec.Offset, Key: rec.Key, Value: rec.Value}
	h := map[string]string{}
	for _, x := range rec.Headers {
		h[x.Key] = string(x.Value)
	}
	switch {
	case h[HeaderOriginTopic] != "":
		l.Envelope = 2
		l.OriginTopic = h[HeaderOriginTopic]
		l.Reason = h[HeaderReason]
		l.Error = h[HeaderError]
		l.Consumer = h[HeaderConsumer]
		if t, err := time.Parse(time.RFC3339Nano, h[HeaderDeadAt]); err == nil {
			l.DeadAt = t
		}
		p, _ := strconv.Atoi(h[HeaderOriginPartition])
		l.OriginPartition = int32(p)
		l.OriginOffset, _ = strconv.ParseInt(h[HeaderOriginOffset], 10, 64)
	case h[v1OriginTopic] != "":
		l.Envelope = 1
		l.OriginTopic = h[v1OriginTopic]
		l.Reason = ReasonInvalid
		l.Error = h[v1Error]
		l.Consumer = h[v1Consumer]
		l.DeadAt = rec.Timestamp.UTC()
		p, _ := strconv.Atoi(h[v1OriginPartition])
		l.OriginPartition = int32(p)
		l.OriginOffset, _ = strconv.ParseInt(h[v1OriginOffset], 10, 64)
	default:
		return l, ErrNotALetter
	}
	return l, nil
}

// Registry is deploy/dlq.yaml: the dead-letter topics sy-audit indexes.
type Registry struct {
	Topics []Entry `yaml:"topics"`
}

// Entry is one registered dead-letter topic.
type Entry struct {
	Group   string `yaml:"group"`
	Owner   string `yaml:"owner,omitempty"`
	Retired bool   `yaml:"retired,omitempty"`
	Note    string `yaml:"note,omitempty"`
}

// RegistryPath is the list of dead-letter topics.
const RegistryPath = "deploy/dlq.yaml"

// LoadRegistry reads deploy/dlq.yaml of the repository at root.
func LoadRegistry(root string) (*Registry, error) {
	data, err := os.ReadFile(filepath.Join(root, RegistryPath))
	if err != nil {
		return nil, err
	}
	var r Registry
	if err := yaml.Unmarshal(data, &r); err != nil {
		return nil, fmt.Errorf("%s: %w", RegistryPath, err)
	}
	seen := map[string]bool{}
	for _, e := range r.Topics {
		if e.Group == "" {
			return nil, fmt.Errorf("%s: an entry needs a group", RegistryPath)
		}
		if seen[e.Group] {
			return nil, fmt.Errorf("%s: %s listed twice", RegistryPath, e.Group)
		}
		seen[e.Group] = true
	}
	return &r, nil
}

// Has reports whether a group's dead-letter topic is registered.
func (r *Registry) Has(group string) bool {
	for _, e := range r.Topics {
		if e.Group == group {
			return true
		}
	}
	return false
}

// TopicNames returns the logical names (without namespace) of every registered topic.
func (r *Registry) TopicNames() []string {
	out := make([]string, 0, len(r.Topics))
	for _, e := range r.Topics {
		out = append(out, topics.DLQPrefix+e.Group)
	}
	return out
}
