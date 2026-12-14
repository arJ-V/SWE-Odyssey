package dlq

// Counting dead letters (ADR 0003): what a group has dead-lettered, by reason, consumer, origin
// partition and envelope, over which span of time; the origin offsets the letters cover, as
// contiguous ranges per origin partition (what a redrive or a replay would have to cover).
//
// Summary works on letters already read (inspect-dlq's reader, or sy-audit's dead_letters rows
// turned back into letters); nothing here talks to the cluster.

import (
	"fmt"
	"sort"
	"strings"
	"time"
)

// Summary counts letters.
type Summary struct {
	Total      int
	ByReason   map[string]int
	ByConsumer map[string]int
	ByOrigin   map[string]int // "<topic>/<partition>"
	ByEnvelope map[int]int
	First      time.Time // earliest dead_at (zero when no letter has one)
	Last       time.Time
	Undated    int // letters without a dead_at
}

// NewSummary returns an empty summary.
func NewSummary() *Summary {
	return &Summary{ByReason: map[string]int{}, ByConsumer: map[string]int{}, ByOrigin: map[string]int{}, ByEnvelope: map[int]int{}}
}

// Summarize counts letters.
func Summarize(letters []Letter) *Summary {
	s := NewSummary()
	for _, l := range letters {
		s.Add(l)
	}
	return s
}

// Add counts one letter.
func (s *Summary) Add(l Letter) {
	s.Total++
	s.ByReason[orDash(l.Reason)]++
	s.ByConsumer[orDash(l.Consumer)]++
	s.ByOrigin[OriginKey(l.OriginTopic, l.OriginPartition)]++
	s.ByEnvelope[l.Envelope]++
	if l.DeadAt.IsZero() {
		s.Undated++
		return
	}
	t := l.DeadAt.UTC()
	if s.First.IsZero() || t.Before(s.First) {
		s.First = t
	}
	if t.After(s.Last) {
		s.Last = t
	}
}

// OriginKey names an origin partition: "<topic>/<partition>".
func OriginKey(topic string, partition int32) string {
	return fmt.Sprintf("%s/%d", orDash(topic), partition)
}

func orDash(s string) string {
	if s == "" {
		return "-"
	}
	return s
}

// Count is one value and how many letters have it.
type Count struct {
	Value string
	N     int
}

// Sorted returns a count map's entries, most first, then by value.
func Sorted(m map[string]int) []Count {
	out := make([]Count, 0, len(m))
	for v, n := range m {
		out = append(out, Count{v, n})
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].N != out[j].N {
			return out[i].N > out[j].N
		}
		return out[i].Value < out[j].Value
	})
	return out
}

// String is a one-line account: "12 letters (invalid 9, undecodable 3) from 2025-10-01 to 2025-10-03".
func (s *Summary) String() string {
	if s.Total == 0 {
		return "no letters"
	}
	var parts []string
	for _, c := range Sorted(s.ByReason) {
		parts = append(parts, fmt.Sprintf("%s %d", c.Value, c.N))
	}
	out := fmt.Sprintf("%d letter", s.Total)
	if s.Total != 1 {
		out += "s"
	}
	out += " (" + strings.Join(parts, ", ") + ")"
	if !s.First.IsZero() {
		out += fmt.Sprintf(" from %s to %s", s.First.Format(time.DateOnly), s.Last.Format(time.DateOnly))
	}
	if s.Undated > 0 {
		out += fmt.Sprintf(", %d without a time", s.Undated)
	}
	return out
}

// OriginRange is a run of consecutive origin offsets of one partition, each dead-lettered.
type OriginRange struct {
	Topic     string
	Partition int32
	From, To  int64          // inclusive
	Letters   int            // letters in the range (more than To-From+1 when a record has several)
	Reasons   map[string]int // reasons in the range
}

func (r OriginRange) String() string {
	span := fmt.Sprintf("%d", r.From)
	if r.To != r.From {
		span = fmt.Sprintf("%d-%d", r.From, r.To)
	}
	var rs []string
	for _, c := range Sorted(r.Reasons) {
		rs = append(rs, fmt.Sprintf("%s %d", c.Value, c.N))
	}
	return fmt.Sprintf("%s@%s (%s)", OriginKey(r.Topic, r.Partition), span, strings.Join(rs, ", "))
}

// OriginRanges groups letters into runs of consecutive origin offsets per origin partition,
// sorted by topic, partition and offset. A gap of one offset or more starts a new run.
func OriginRanges(letters []Letter) []OriginRange {
	type part struct {
		topic string
		p     int32
	}
	by := map[part][]Letter{}
	for _, l := range letters {
		k := part{l.OriginTopic, l.OriginPartition}
		by[k] = append(by[k], l)
	}
	keys := make([]part, 0, len(by))
	for k := range by {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool {
		if keys[i].topic != keys[j].topic {
			return keys[i].topic < keys[j].topic
		}
		return keys[i].p < keys[j].p
	})
	var out []OriginRange
	for _, k := range keys {
		ls := by[k]
		sort.SliceStable(ls, func(i, j int) bool { return ls[i].OriginOffset < ls[j].OriginOffset })
		var cur *OriginRange
		for _, l := range ls {
			if cur == nil || l.OriginOffset > cur.To+1 {
				out = append(out, OriginRange{Topic: k.topic, Partition: k.p, From: l.OriginOffset, To: l.OriginOffset, Reasons: map[string]int{}})
				cur = &out[len(out)-1]
			}
			cur.To = l.OriginOffset
			cur.Letters++
			cur.Reasons[orDash(l.Reason)]++
		}
	}
	return out
}
