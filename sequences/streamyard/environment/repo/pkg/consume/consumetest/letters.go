package consumetest

import (
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

// DLQ creates the dead-letter topic of a group (given without namespace, as consume.Config takes
// it) and returns a dlq.Writer for it on a producer of the cluster, as a service's main.go builds
// one. The topic has one partition, like the deployed dead-letter topics.
func (c *Cluster) DLQ(t testing.TB, group, service string) *dlq.Writer {
	t.Helper()
	c.CreateTopic(t, topics.DLQ(group), 1, nil)
	cl := c.Client(t, kafkax.ProducerOptions()...)
	return dlq.NewWriter(cl, group, service)
}

// Letters reads every record of a group's dead-letter topic (in the current namespace) and
// parses it as a letter. A record that is not a letter fails the test.
func (c *Cluster) Letters(t testing.TB, group string) []dlq.Letter {
	t.Helper()
	var out []dlq.Letter
	for _, rec := range c.Records(t, topics.DLQ(group), 0) {
		l, err := dlq.Parse(rec)
		if err != nil {
			t.Fatalf("%s@%d: %v", rec.Topic, rec.Offset, err)
		}
		out = append(out, l)
	}
	return out
}

// WaitLetters waits until a group's dead-letter topic holds at least n letters and returns them.
func (c *Cluster) WaitLetters(t testing.TB, group string, n int, timeout time.Duration) []dlq.Letter {
	t.Helper()
	deadline := time.Now().Add(timeout)
	topic := topics.DLQ(group)
	for {
		if c.HighWatermarks(t, topic)[0] >= int64(n) {
			return c.Letters(t, group)
		}
		if time.Now().After(deadline) {
			t.Fatalf("%s: %d letters, want %d", topic, c.HighWatermarks(t, topic)[0], n)
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// Header returns the value of a record header ("" when absent).
func Header(rec *kgo.Record, key string) string {
	for _, h := range rec.Headers {
		if h.Key == key {
			return string(h.Value)
		}
	}
	return ""
}
