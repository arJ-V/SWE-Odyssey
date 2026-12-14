package natsx

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/nats-io/nats.go/jetstream"
	"gopkg.in/yaml.v3"
)

// Names the system uses (deploy/nats/streams.yaml declares the streams).
const (
	DeliverStream   = "DELIVER"
	WorkersConsumer = "workers"
	LegacyStream    = "LEGACY"
	LegacyConsumer  = "legacy-fanout"
	LegacySubject   = "relay.legacy.events"
)

// DeliverSubject is the subject of a tenant's delivery jobs.
func DeliverSubject(tenant string) string { return "relay.deliver." + tenant }

// ChangeSubject is the core subject a config change of this kind is broadcast on.
func ChangeSubject(kind string) string { return "relay.changes." + kind }

// StreamSpec is one stream of deploy/nats/streams.yaml.
type StreamSpec struct {
	Name      string         `yaml:"name"`
	Subjects  []string       `yaml:"subjects"`
	Retention string         `yaml:"retention"`         // workqueue | limits
	Storage   string         `yaml:"storage,omitempty"` // file | memory
	MaxAge    string         `yaml:"max_age,omitempty"`
	Consumers []ConsumerSpec `yaml:"consumers,omitempty"`
}

// ConsumerSpec is one durable pull consumer of a stream.
type ConsumerSpec struct {
	Durable       string `yaml:"durable"`
	AckWait       string `yaml:"ack_wait"`
	MaxDeliver    int    `yaml:"max_deliver"`
	MaxAckPending int    `yaml:"max_ack_pending"`
}

// StreamsFile is deploy/nats/streams.yaml, or streams.lock (names, subjects and retention only).
type StreamsFile struct {
	Streams []StreamSpec `yaml:"streams"`
}

// LoadStreams reads a streams file.
func LoadStreams(path string) (*StreamsFile, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var f StreamsFile
	if err := yaml.Unmarshal(raw, &f); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return &f, nil
}

// Names lists the file's stream names, sorted.
func (f *StreamsFile) Names() []string {
	var names []string
	for _, s := range f.Streams {
		names = append(names, s.Name)
	}
	sort.Strings(names)
	return names
}

// LockSum is the sum relayctl nats lock records on the last line of streams.lock: the sha256 of
// the lock's other lines. A lock whose recorded sum differs was edited by hand.
func LockSum(text string) string {
	var lines []string
	for _, line := range strings.Split(text, "\n") {
		if !strings.HasPrefix(line, "sum: ") {
			lines = append(lines, line)
		}
	}
	sum := sha256.Sum256([]byte(strings.Join(lines, "\n")))
	return hex.EncodeToString(sum[:])
}

// RecordedLockSum is the sum recorded in a lock's text, or "" if it has none.
func RecordedLockSum(text string) string {
	for _, line := range strings.Split(text, "\n") {
		if strings.HasPrefix(line, "sum: ") {
			return strings.TrimSpace(strings.TrimPrefix(line, "sum: "))
		}
	}
	return ""
}

// LockHeader opens streams.lock.
const LockHeader = "# The streams this release ships. relayctl nats lock writes this file from streams.yaml, with its\n" +
	"# sum on the last line: a lock edited by hand fails relayctl verify (C9). A stream that leaves\n" +
	"# streams.yaml stays here until an ops step deletes it (ADR 0009).\n"

// EnsureStream creates the stream or brings its configuration to the spec. It never deletes
// anything (ADR 0009: a stream leaves only through an ops step).
func EnsureStream(ctx context.Context, js jetstream.JetStream, s StreamSpec) (created bool, err error) {
	cfg := jetstream.StreamConfig{Name: s.Name, Subjects: s.Subjects, Storage: jetstream.FileStorage, Replicas: 1}
	switch strings.ToLower(s.Retention) {
	case "workqueue", "":
		cfg.Retention = jetstream.WorkQueuePolicy
	case "limits":
		cfg.Retention = jetstream.LimitsPolicy
	default:
		return false, fmt.Errorf("stream %s: unknown retention %q", s.Name, s.Retention)
	}
	if strings.ToLower(s.Storage) == "memory" {
		cfg.Storage = jetstream.MemoryStorage
	}
	if s.MaxAge != "" {
		d, err := time.ParseDuration(s.MaxAge)
		if err != nil {
			return false, fmt.Errorf("stream %s: max_age: %w", s.Name, err)
		}
		cfg.MaxAge = d
	}
	_, err = js.Stream(ctx, s.Name)
	created = errors.Is(err, jetstream.ErrStreamNotFound)
	if err != nil && !created {
		return false, err
	}
	stream, err := js.CreateOrUpdateStream(ctx, cfg)
	if err != nil {
		return false, fmt.Errorf("stream %s: %w", s.Name, err)
	}
	for _, c := range s.Consumers {
		cc := jetstream.ConsumerConfig{Durable: c.Durable, AckPolicy: jetstream.AckExplicitPolicy,
			MaxDeliver: c.MaxDeliver, MaxAckPending: c.MaxAckPending}
		if c.AckWait != "" {
			if cc.AckWait, err = time.ParseDuration(c.AckWait); err != nil {
				return false, fmt.Errorf("consumer %s: ack_wait: %w", c.Durable, err)
			}
		}
		if cc.MaxDeliver == 0 {
			cc.MaxDeliver = -1
		}
		if _, err := stream.CreateOrUpdateConsumer(ctx, cc); err != nil {
			return false, fmt.Errorf("consumer %s on %s: %w", c.Durable, s.Name, err)
		}
	}
	return created, nil
}

// DeleteStream removes a stream; a stream that is already gone is not an error.
func DeleteStream(ctx context.Context, js jetstream.JetStream, name string) (deleted bool, err error) {
	err = js.DeleteStream(ctx, name)
	if errors.Is(err, jetstream.ErrStreamNotFound) {
		return false, nil
	}
	return err == nil, err
}

// LiveStreams lists the streams of the connected account.
func LiveStreams(ctx context.Context, js jetstream.JetStream) ([]*jetstream.StreamInfo, error) {
	var out []*jetstream.StreamInfo
	list := js.ListStreams(ctx)
	for info := range list.Info() {
		out = append(out, info)
	}
	if err := list.Err(); err != nil {
		return nil, err
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Config.Name < out[j].Config.Name })
	return out, nil
}
