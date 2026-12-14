package dlq_test

import (
	"fmt"
	"strings"
	"testing"
	"time"

	"streamyard/pkg/dlq"
)

// Counting letters and their origin ranges.

func letter(origin string, p int32, off int64, reason string, at string, envelope int) dlq.Letter {
	l := dlq.Letter{OriginTopic: origin, OriginPartition: p, OriginOffset: off, Reason: reason, Consumer: "sy-payments", Envelope: envelope}
	if at != "" {
		t, err := time.Parse(time.RFC3339, at)
		if err != nil {
			panic(err)
		}
		l.DeadAt = t
	}
	return l
}

func TestSummarizeCountsEveryWay(t *testing.T) {
	letters := []dlq.Letter{
		letter("payments.v1", 2, 100, dlq.ReasonInvalid, "2025-10-02T10:00:00Z", 2),
		letter("payments.v1", 2, 101, dlq.ReasonInvalid, "2025-10-01T09:00:00+02:00", 2),
		letter("payments.v1", 4, 7, dlq.ReasonUndecodable, "2025-10-03T23:59:00Z", 2),
		letter("payments.v1", 4, 9, dlq.ReasonInvalid, "", 1),
	}
	letters[3].Consumer = ""
	s := dlq.Summarize(letters)
	if s.Total != 4 || s.ByReason["invalid"] != 3 || s.ByReason["undecodable"] != 1 || s.ByConsumer["sy-payments"] != 3 || s.ByConsumer["-"] != 1 {
		t.Errorf("counts %+v", s)
	}
	if s.ByOrigin["payments.v1/2"] != 2 || s.ByOrigin["payments.v1/4"] != 2 || s.ByEnvelope[1] != 1 || s.ByEnvelope[2] != 3 {
		t.Errorf("origins %v envelopes %v", s.ByOrigin, s.ByEnvelope)
	}
	if s.First.Format(time.RFC3339) != "2025-10-01T07:00:00Z" || s.Last.Format(time.RFC3339) != "2025-10-03T23:59:00Z" || s.Undated != 1 {
		t.Errorf("span %s - %s, undated %d", s.First, s.Last, s.Undated)
	}
	if got := s.String(); got != "4 letters (invalid 3, undecodable 1) from 2025-10-01 to 2025-10-03, 1 without a time" {
		t.Errorf("String = %q", got)
	}
	if got := dlq.Summarize(nil).String(); got != "no letters" {
		t.Errorf("empty: %q", got)
	}
	if got := dlq.Summarize(letters[:1]).String(); !strings.HasPrefix(got, "1 letter (invalid 1)") {
		t.Errorf("one: %q", got)
	}
}

func TestSortedIsMostFirstThenByValue(t *testing.T) {
	got := dlq.Sorted(map[string]int{"late": 2, "invalid": 5, "undecodable": 2})
	want := []dlq.Count{{"invalid", 5}, {"late", 2}, {"undecodable", 2}}
	if fmt.Sprint(got) != fmt.Sprint(want) {
		t.Errorf("Sorted = %v, want %v", got, want)
	}
}

func TestOriginRangesAreRunsOfConsecutiveOffsets(t *testing.T) {
	letters := []dlq.Letter{
		letter("orders.v2", 1, 12, dlq.ReasonInvalid, "", 2),
		letter("orders.v2", 1, 10, dlq.ReasonInvalid, "", 2),
		letter("orders.v2", 1, 11, dlq.ReasonLate, "", 2),
		letter("orders.v2", 1, 11, dlq.ReasonLate, "", 2), // the same record twice
		letter("orders.v2", 1, 14, dlq.ReasonInvalid, "", 2),
		letter("orders.v2", 0, 3, dlq.ReasonUndecodable, "", 2),
		letter("payments.v1", 0, 3, dlq.ReasonInvalid, "", 1),
	}
	var got []string
	for _, r := range dlq.OriginRanges(letters) {
		got = append(got, fmt.Sprintf("%s [%d letters]", r, r.Letters))
	}
	want := []string{
		"orders.v2/0@3 (undecodable 1) [1 letters]",
		"orders.v2/1@10-12 (invalid 2, late 2) [4 letters]",
		"orders.v2/1@14 (invalid 1) [1 letters]",
		"payments.v1/0@3 (invalid 1) [1 letters]",
	}
	if strings.Join(got, "\n") != strings.Join(want, "\n") {
		t.Errorf("ranges:\n%s\nwant:\n%s", strings.Join(got, "\n"), strings.Join(want, "\n"))
	}
	if dlq.OriginRanges(nil) != nil {
		t.Error("no letters, some ranges")
	}
}
