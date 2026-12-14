package kafkax

import (
	"context"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kfake"
	"github.com/twmb/franz-go/pkg/kgo"
)

// The identity comes from the environment first, then from the credentials file SY_CREDENTIALS
// names (read once per process; the tests reset that).

func resetFile(t *testing.T, body string) {
	t.Helper()
	path := ""
	if body != "" {
		path = filepath.Join(t.TempDir(), "credentials.env")
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	for _, k := range []string{"KAFKA_BROKERS", "KAFKA_USER", "KAFKA_PASSWORD", "KAFKA_SASL_MECHANISM", "SR_URL", "SR_USER", "SR_PASSWORD"} {
		t.Setenv(k, "")
	}
	t.Setenv("SY_CREDENTIALS", path)
	fileOnce = sync.Once{}
	t.Cleanup(func() { fileOnce = sync.Once{} })
}

func TestFromEnvDefaults(t *testing.T) {
	resetFile(t, "")
	t.Setenv("KAFKA_BROKERS", " redpanda:9092 , ,redpanda-2:9092")
	t.Setenv("KAFKA_USER", "builder")
	t.Setenv("KAFKA_PASSWORD", "pw")
	id, err := FromEnv()
	if err != nil {
		t.Fatal(err)
	}
	if len(id.Brokers) != 2 || id.Brokers[0] != "redpanda:9092" || id.Brokers[1] != "redpanda-2:9092" {
		t.Errorf("brokers %q, want the two, trimmed", id.Brokers)
	}
	if id.Mechanism != "SCRAM-SHA-256" || id.SRURL != "http://redpanda:8081" {
		t.Errorf("mechanism %q registry %q", id.Mechanism, id.SRURL)
	}
	if id.SRUser != "builder" || id.SRPass != "pw" {
		t.Errorf("registry identity %q/%q, want the Kafka identity", id.SRUser, id.SRPass)
	}
}

func TestFromEnvNeedsBrokers(t *testing.T) {
	resetFile(t, "")
	if _, err := FromEnv(); err == nil {
		t.Fatal("FromEnv without KAFKA_BROKERS = nil error")
	}
}

func TestTheCredentialsFileFillsWhatTheEnvironmentLacks(t *testing.T) {
	resetFile(t, "# issued for this run\nKAFKA_BROKERS=redpanda:9092\nKAFKA_USER = verifier\nKAFKA_PASSWORD=a=b\n\nSR_URL=http://registry:8081\nnot a setting\n")
	t.Setenv("KAFKA_USER", "builder")
	id, err := FromEnv()
	if err != nil {
		t.Fatal(err)
	}
	if id.User != "builder" {
		t.Errorf("user %q: the environment wins over the file", id.User)
	}
	if id.Password != "a=b" {
		t.Errorf("password %q: only the first = separates the key", id.Password)
	}
	if id.SRURL != "http://registry:8081" || len(id.Brokers) != 1 {
		t.Errorf("identity %+v", id)
	}
	if Lookup("KAFKA_SASL_MECHANISM") != "" {
		t.Error("Lookup of a key in neither place is not empty")
	}
}

func TestAMissingCredentialsFileIsNotAnError(t *testing.T) {
	resetFile(t, "")
	t.Setenv("SY_CREDENTIALS", filepath.Join(t.TempDir(), "absent.env"))
	t.Setenv("KAFKA_BROKERS", "redpanda:9092")
	if _, err := FromEnv(); err != nil {
		t.Fatal(err)
	}
}

func TestOptionsAddSASLOnlyForAUser(t *testing.T) {
	plain := Identity{Brokers: []string{"a:9092"}}
	withUser := Identity{Brokers: []string{"a:9092"}, User: "u", Password: "p", Mechanism: "SCRAM-SHA-512"}
	if len(withUser.Options()) != len(plain.Options())+1 {
		t.Errorf("%d options with a user, %d without; want one more (SASL)", len(withUser.Options()), len(plain.Options()))
	}
	if len(ProducerOptions()) == 0 {
		t.Error("no producer options")
	}
}

func TestEndOffsetsAndOffsetsAt(t *testing.T) {
	c, err := kfake.NewCluster(kfake.NumBrokers(1), kfake.SeedTopics(2, "payments.v1"))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	resetFile(t, "")
	t.Setenv("KAFKA_BROKERS", c.ListenAddrs()[0])
	adm, cl, err := NewAdmin()
	if err != nil {
		t.Fatal(err)
	}
	defer cl.Close()
	prod, err := NewClient(kgo.RecordPartitioner(kgo.ManualPartitioner()))
	if err != nil {
		t.Fatal(err)
	}
	defer prod.Close()
	t0 := time.Date(2026, 9, 10, 12, 0, 0, 0, time.UTC)
	for i := 0; i < 4; i++ {
		rec := &kgo.Record{Topic: "payments.v1", Partition: 0, Value: []byte("p"), Timestamp: t0.Add(time.Duration(i) * time.Hour)}
		if err := prod.ProduceSync(context.Background(), rec).FirstErr(); err != nil {
			t.Fatal(err)
		}
	}
	ends, err := EndOffsets(context.Background(), adm, "payments.v1")
	if err != nil || ends["payments.v1"][0] != 4 || ends["payments.v1"][1] != 0 {
		t.Fatalf("EndOffsets = %v, %v", ends, err)
	}
	at, err := OffsetsAt(context.Background(), adm, "payments.v1", t0.Add(90*time.Minute))
	if err != nil || at[0] != 2 {
		t.Fatalf("OffsetsAt(13:30) = %v, %v; want partition 0 at offset 2 (the 14:00 record)", at, err)
	}
	if _, err := EndOffsets(context.Background(), adm, "no-such-topic"); err == nil {
		t.Error("EndOffsets of an unknown topic = nil error")
	}
}
