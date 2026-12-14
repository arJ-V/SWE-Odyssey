// Package audit indexes dead letters (sy-audit, group audit-indexer): every letter on a topic of
// deploy/dlq.yaml becomes a row of dead_letters, which the API's dead-letter view and
// customer service read. Indexing is idempotent by the letter's own position.
package audit

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

// Indexer writes dead_letters.
type Indexer struct {
	Pool *pgxpool.Pool
}

// Handle indexes one letter.
func (ix *Indexer) Handle(ctx context.Context, rec *kgo.Record) error {
	l, err := dlq.Parse(rec)
	if errors.Is(err, dlq.ErrNotALetter) {
		return nil // not ours to index; the topic's owner sees it in inspect-dlq
	}
	if err != nil {
		return err
	}
	var deadAt *time.Time
	if !l.DeadAt.IsZero() {
		t := l.DeadAt.UTC()
		deadAt = &t
	}
	_, err = ix.Pool.Exec(ctx, `
INSERT INTO dead_letters (dlq_topic, dlq_partition, dlq_offset, origin_topic, origin_partition, origin_offset,
                          reason, error, consumer, dead_at, envelope)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
ON CONFLICT (dlq_topic, dlq_partition, dlq_offset) DO NOTHING`,
		topics.Strip(rec.Topic), rec.Partition, rec.Offset, l.OriginTopic, l.OriginPartition, l.OriginOffset,
		l.Reason, l.Error, l.Consumer, deadAt, l.Envelope)
	return err
}

// Letter is a row of dead_letters.
type Letter struct {
	DLQTopic        string     `json:"dlq_topic"`
	DLQPartition    int32      `json:"dlq_partition"`
	DLQOffset       int64      `json:"dlq_offset"`
	OriginTopic     *string    `json:"origin_topic"`
	OriginPartition *int32     `json:"origin_partition"`
	OriginOffset    *int64     `json:"origin_offset"`
	Reason          *string    `json:"reason"`
	Error           *string    `json:"error"`
	Consumer        *string    `json:"consumer"`
	DeadAt          *time.Time `json:"dead_at"`
	Envelope        int16      `json:"envelope"`
}

// List lists the letters of a group's topic (all groups when group is ""), newest first.
func List(ctx context.Context, pool *pgxpool.Pool, group, reason string, limit int) ([]Letter, error) {
	topic := ""
	if group != "" {
		topic = topics.DLQPrefix + group
	}
	rows, err := pool.Query(ctx, `
SELECT dlq_topic, dlq_partition, dlq_offset, origin_topic, origin_partition, origin_offset, reason, error, consumer, dead_at, envelope
FROM dead_letters
WHERE ($1 = '' OR dlq_topic = $1) AND ($2 = '' OR reason = $2)
ORDER BY dead_at DESC NULLS LAST, dlq_topic, dlq_offset DESC
LIMIT $3`, topic, reason, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Letter{}
	for rows.Next() {
		var l Letter
		if err := rows.Scan(&l.DLQTopic, &l.DLQPartition, &l.DLQOffset, &l.OriginTopic, &l.OriginPartition, &l.OriginOffset,
			&l.Reason, &l.Error, &l.Consumer, &l.DeadAt, &l.Envelope); err != nil {
			return nil, err
		}
		out = append(out, l)
	}
	return out, rows.Err()
}
