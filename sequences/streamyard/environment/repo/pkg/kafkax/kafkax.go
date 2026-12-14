// Package kafkax builds franz-go clients for streamyard's processes and tools: the brokers and
// SASL/SCRAM identity from the environment (ADR 0014), and the client options every process uses.
//
// The identity comes, in order, from KAFKA_USER / KAFKA_PASSWORD in the environment or from the
// credentials file named by SY_CREDENTIALS (KEY=VALUE lines, as the platform writes them). Never
// put a password in deploy/ or in a process's arguments.
package kafkax

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
	"github.com/twmb/franz-go/pkg/sasl/scram"
)

// Identity is a Kafka and schema registry identity.
type Identity struct {
	Brokers   []string
	User      string
	Password  string
	Mechanism string
	SRURL     string
	SRUser    string
	SRPass    string
}

var (
	fileOnce sync.Once
	fileVals map[string]string
)

// credentialsFile reads the file SY_CREDENTIALS points at, once per process.
func credentialsFile() map[string]string {
	fileOnce.Do(func() {
		fileVals = map[string]string{}
		path := os.Getenv("SY_CREDENTIALS")
		if path == "" {
			return
		}
		f, err := os.Open(path)
		if err != nil {
			return
		}
		defer f.Close()
		sc := bufio.NewScanner(f)
		for sc.Scan() {
			line := strings.TrimSpace(sc.Text())
			if line == "" || strings.HasPrefix(line, "#") {
				continue
			}
			k, v, ok := strings.Cut(line, "=")
			if ok {
				fileVals[strings.TrimSpace(k)] = strings.TrimSpace(v)
			}
		}
	})
	return fileVals
}

// Lookup returns a setting from the environment, falling back to the credentials file.
func Lookup(key string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return credentialsFile()[key]
}

// FromEnv returns the identity of this process.
func FromEnv() (Identity, error) {
	id := Identity{
		User:      Lookup("KAFKA_USER"),
		Password:  Lookup("KAFKA_PASSWORD"),
		Mechanism: Lookup("KAFKA_SASL_MECHANISM"),
		SRURL:     Lookup("SR_URL"),
		SRUser:    Lookup("SR_USER"),
		SRPass:    Lookup("SR_PASSWORD"),
	}
	brokers := Lookup("KAFKA_BROKERS")
	if brokers == "" {
		return id, errors.New("kafkax: KAFKA_BROKERS is not set")
	}
	for _, b := range strings.Split(brokers, ",") {
		if b = strings.TrimSpace(b); b != "" {
			id.Brokers = append(id.Brokers, b)
		}
	}
	if id.Mechanism == "" {
		id.Mechanism = "SCRAM-SHA-256"
	}
	if id.SRURL == "" {
		id.SRURL = "http://redpanda:8081"
	}
	if id.SRUser == "" {
		id.SRUser, id.SRPass = id.User, id.Password
	}
	return id, nil
}

// Options returns the base client options for an identity: brokers, SASL, and the timeouts every
// streamyard process uses. Callers add their own (consumer group, partitioner, ...).
func (id Identity) Options() []kgo.Opt {
	opts := []kgo.Opt{
		kgo.SeedBrokers(id.Brokers...),
		kgo.DialTimeout(10 * time.Second),
		kgo.RequestTimeoutOverhead(15 * time.Second),
		kgo.RetryTimeout(60 * time.Second),
		kgo.MetadataMinAge(2 * time.Second),
	}
	if id.User != "" {
		auth := scram.Auth{User: id.User, Pass: id.Password}
		switch strings.ToUpper(id.Mechanism) {
		case "SCRAM-SHA-512":
			opts = append(opts, kgo.SASL(auth.AsSha512Mechanism()))
		default:
			opts = append(opts, kgo.SASL(auth.AsSha256Mechanism()))
		}
	}
	return opts
}

// NewClient returns a client for this process's identity with the extra options.
func NewClient(extra ...kgo.Opt) (*kgo.Client, error) {
	id, err := FromEnv()
	if err != nil {
		return nil, err
	}
	return kgo.NewClient(append(id.Options(), extra...)...)
}

// NewAdmin returns an admin client (and the client under it, which the caller closes).
func NewAdmin() (*kadm.Client, *kgo.Client, error) {
	cl, err := NewClient()
	if err != nil {
		return nil, nil, err
	}
	return kadm.NewClient(cl), cl, nil
}

// ProducerOptions are the options of a producer that must not lose or reorder records: idempotent,
// acks from all replicas, and a short linger.
func ProducerOptions() []kgo.Opt {
	return []kgo.Opt{
		kgo.RequiredAcks(kgo.AllISRAcks()),
		kgo.ProducerLinger(5 * time.Millisecond),
		kgo.ProducerBatchCompression(kgo.ZstdCompression(), kgo.NoCompression()),
		kgo.RecordDeliveryTimeout(30 * time.Second),
	}
}

// EndOffsets returns the high watermark of every partition of the topics.
func EndOffsets(ctx context.Context, adm *kadm.Client, topics ...string) (map[string]map[int32]int64, error) {
	ends, err := adm.ListEndOffsets(ctx, topics...)
	if err != nil {
		return nil, err
	}
	out := map[string]map[int32]int64{}
	var firstErr error
	ends.Each(func(o kadm.ListedOffset) {
		if o.Err != nil && firstErr == nil {
			firstErr = fmt.Errorf("end offsets of %s/%d: %w", o.Topic, o.Partition, o.Err)
			return
		}
		if out[o.Topic] == nil {
			out[o.Topic] = map[int32]int64{}
		}
		out[o.Topic][o.Partition] = o.Offset
	})
	return out, firstErr
}

// OffsetsAt returns, per partition of a topic, the first offset whose timestamp is at or after t
// (the end offset when there is none).
func OffsetsAt(ctx context.Context, adm *kadm.Client, topic string, t time.Time) (map[int32]int64, error) {
	listed, err := adm.ListOffsetsAfterMilli(ctx, t.UnixMilli(), topic)
	if err != nil {
		return nil, err
	}
	out := map[int32]int64{}
	var firstErr error
	listed.Each(func(o kadm.ListedOffset) {
		if o.Err != nil && firstErr == nil {
			firstErr = fmt.Errorf("offsets of %s/%d at %s: %w", o.Topic, o.Partition, t.Format(time.RFC3339), o.Err)
			return
		}
		out[o.Partition] = o.Offset
	})
	return out, firstErr
}
