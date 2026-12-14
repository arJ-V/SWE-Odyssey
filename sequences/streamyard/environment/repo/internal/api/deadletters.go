package api

// Dead letters one at a time, and counted (ADR 0003). The index is dead_letters, which sy-audit
// fills from every topic of deploy/dlq.yaml; it holds the envelope's headers, not the original
// bytes (streamctl inspect-dlq reads those from the topic).
//
//	GET /v1/dead-letters/summary?group=&since=
//	GET /v1/dead-letters/{topic}/{partition}/{offset}
//
// The summary counts letters per group and reason, with the first and last dead_at and how many
// came in each envelope version. A single letter is addressed by its own position (the dead-letter
// topic's logical name, partition, offset, as the list at /v1/dead-letters gives them); it also
// lists the other letters filed from the same origin record, which is how a letter that was
// redriven and dead-lettered again shows up.

import (
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"streamyard/internal/audit"
	"streamyard/pkg/topics"
)

// reasonCount is one reason within a group.
type reasonCount struct {
	Reason      string     `json:"reason"`
	Count       int64      `json:"count"`
	FirstDeadAt *time.Time `json:"first_dead_at"`
	LastDeadAt  *time.Time `json:"last_dead_at"`
	EnvelopeV1  int64      `json:"envelope_v1"`
	EnvelopeV2  int64      `json:"envelope_v2"`
}

// groupCount is one consumer group's letters.
type groupCount struct {
	Group    string         `json:"group"`
	DLQTopic string         `json:"dlq_topic"`
	Count    int64          `json:"count"`
	Reasons  []*reasonCount `json:"reasons"`
}

func (s *Server) deadLetterSummary(r *http.Request) (any, error) {
	q := r.URL.Query()
	group := strings.TrimSpace(q.Get("group"))
	topic := ""
	if group != "" {
		topic = topics.DLQPrefix + group
	}
	since, err := timeParam(r, "since", time.Time{})
	if err != nil {
		return nil, err
	}
	rows, err := s.Pool.Query(r.Context(), `
SELECT dlq_topic, coalesce(reason, ''), count(*), min(dead_at), max(dead_at),
       count(*) FILTER (WHERE envelope = 1), count(*) FILTER (WHERE envelope = 2)
FROM dead_letters
WHERE ($1 = '' OR dlq_topic = $1) AND ($2::timestamptz IS NULL OR dead_at >= $2)
GROUP BY dlq_topic, coalesce(reason, '')
ORDER BY dlq_topic, 2`, topic, nullTime(since))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	byTopic := map[string]*groupCount{}
	var total int64
	for rows.Next() {
		var t string
		rc := &reasonCount{}
		if err := rows.Scan(&t, &rc.Reason, &rc.Count, &rc.FirstDeadAt, &rc.LastDeadAt, &rc.EnvelopeV1, &rc.EnvelopeV2); err != nil {
			return nil, err
		}
		utcPtr(rc.FirstDeadAt)
		utcPtr(rc.LastDeadAt)
		g := byTopic[t]
		if g == nil {
			g = &groupCount{Group: topics.GroupOfDLQ(t), DLQTopic: t}
			byTopic[t] = g
		}
		g.Reasons = append(g.Reasons, rc)
		g.Count += rc.Count
		total += rc.Count
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	groups := make([]*groupCount, 0, len(byTopic))
	for _, g := range byTopic {
		groups = append(groups, g)
	}
	sort.Slice(groups, func(i, j int) bool { return groups[i].Group < groups[j].Group })
	body := map[string]any{"count": total, "groups": groups}
	if !since.IsZero() {
		body["since"] = since.Format(time.RFC3339)
	}
	return body, nil
}

// nullTime is nil for the zero time, so a query can treat it as "no bound".
func nullTime(t time.Time) any {
	if t.IsZero() {
		return nil
	}
	return t
}

func utcPtr(t *time.Time) {
	if t != nil {
		*t = t.UTC()
	}
}

// letterPosition reads {topic}/{partition}/{offset}. The topic is the dead-letter topic's logical
// name (dlq.<group>); a namespaced name is accepted and stripped, as sy-audit strips it.
func letterPosition(r *http.Request) (string, int32, int64, error) {
	topic := topics.Strip(r.PathValue("topic"))
	if !topics.IsDLQ(topic) {
		return "", 0, 0, badRequest("%s is not a dead-letter topic (dlq.<group>)", r.PathValue("topic"))
	}
	p, err := strconv.ParseInt(r.PathValue("partition"), 10, 32)
	if err != nil || p < 0 {
		return "", 0, 0, badRequest("partition must be a non-negative integer")
	}
	o, err := strconv.ParseInt(r.PathValue("offset"), 10, 64)
	if err != nil || o < 0 {
		return "", 0, 0, badRequest("offset must be a non-negative integer")
	}
	return topic, int32(p), o, nil
}

const letterColumns = `dlq_topic, dlq_partition, dlq_offset, origin_topic, origin_partition, origin_offset, reason, error, consumer, dead_at, envelope`

func scanLetter(row interface{ Scan(...any) error }) (audit.Letter, error) {
	var l audit.Letter
	err := row.Scan(&l.DLQTopic, &l.DLQPartition, &l.DLQOffset, &l.OriginTopic, &l.OriginPartition, &l.OriginOffset,
		&l.Reason, &l.Error, &l.Consumer, &l.DeadAt, &l.Envelope)
	utcPtr(l.DeadAt)
	return l, err
}

func (s *Server) getDeadLetter(r *http.Request) (any, error) {
	topic, partition, offset, err := letterPosition(r)
	if err != nil {
		return nil, err
	}
	l, err := scanLetter(s.Pool.QueryRow(r.Context(), `SELECT `+letterColumns+`
FROM dead_letters WHERE dlq_topic = $1 AND dlq_partition = $2 AND dlq_offset = $3`, topic, partition, offset))
	if isNoRows(err) {
		return nil, notFound("no letter at %s/%d/%d (not indexed yet, or not a letter)", topic, partition, offset)
	}
	if err != nil {
		return nil, err
	}
	same := []audit.Letter{}
	if l.OriginTopic != nil && l.OriginPartition != nil && l.OriginOffset != nil {
		rows, err := s.Pool.Query(r.Context(), `SELECT `+letterColumns+`
FROM dead_letters
WHERE origin_topic = $1 AND origin_partition = $2 AND origin_offset = $3
  AND NOT (dlq_topic = $4 AND dlq_partition = $5 AND dlq_offset = $6)
ORDER BY dead_at NULLS LAST, dlq_topic, dlq_partition, dlq_offset`, *l.OriginTopic, *l.OriginPartition, *l.OriginOffset, topic, partition, offset)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		for rows.Next() {
			x, err := scanLetter(rows)
			if err != nil {
				return nil, err
			}
			same = append(same, x)
		}
		if err := rows.Err(); err != nil {
			return nil, err
		}
	}
	return map[string]any{"dead_letter": l, "group": topics.GroupOfDLQ(l.DLQTopic), "same_origin": same}, nil
}
