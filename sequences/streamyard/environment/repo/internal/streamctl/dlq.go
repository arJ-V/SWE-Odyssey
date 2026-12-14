package streamctl

import (
	"context"
	"fmt"
	"strconv"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/topics"
)

func init() {
	register("inspect-dlq", "list a group's dead letters (--reason R, --count N)", runInspectDLQ)
	register("dlq", "dlq redrive GROUP [--reason R] [--dry-run]: re-produce letters to their origin", runDLQ)
	register("replay", "replay --group G --from TIME|OFFSET|earliest [--topic T]: re-deliver from a point", runReplay)
}

// readLetters reads every record of a group's dead-letter topic.
func readLetters(ctx context.Context, group string) ([]*kgo.Record, error) {
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return nil, err
	}
	defer cl.Close()
	topic := topics.DLQ(group)
	ends, err := kafkax.EndOffsets(ctx, adm, topic)
	if err != nil {
		return nil, err
	}
	if len(ends[topic]) == 0 {
		return nil, fmt.Errorf("no dead-letter topic %s", topic)
	}
	assign := map[int32]kgo.Offset{}
	want := 0
	for p, end := range ends[topic] {
		if end > 0 {
			assign[p] = kgo.NewOffset().AtStart()
			want++
		}
	}
	var out []*kgo.Record
	if want == 0 {
		return out, nil
	}
	rd, err := kafkax.NewClient(kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: assign}))
	if err != nil {
		return nil, err
	}
	defer rd.Close()
	pctx, cancel := context.WithTimeout(ctx, time.Minute)
	defer cancel()
	for want > 0 {
		fs := rd.PollFetches(pctx)
		if pctx.Err() != nil {
			return nil, fmt.Errorf("reading %s: %w", topic, pctx.Err())
		}
		for _, r := range fs.Records() {
			if r.Offset >= ends[topic][r.Partition] {
				continue
			}
			out = append(out, r)
			if r.Offset == ends[topic][r.Partition]-1 {
				want--
			}
		}
	}
	return out, nil
}

func runInspectDLQ(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("inspect-dlq")
	reason := fs.String("reason", "", "only letters with this reason")
	count := fs.Int("count", 0, "show at most this many (0: all)")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 1 {
		return usage("usage: streamctl inspect-dlq GROUP [--reason R]")
	}
	recs, err := readLetters(ctx, pos[0])
	if err != nil {
		return err
	}
	shown, byReason := 0, map[string]int{}
	for _, r := range recs {
		l, err := dlq.Parse(r)
		if err != nil {
			c.printf("%s/%d@%d: %v\n", topics.Strip(r.Topic), r.Partition, r.Offset, err)
			continue
		}
		byReason[l.Reason]++
		if *reason != "" && l.Reason != *reason {
			continue
		}
		if *count > 0 && shown >= *count {
			continue
		}
		shown++
		c.printf("%s/%d@%d origin=%s/%d@%d reason=%s consumer=%s dead_at=%s envelope=v%d key=%s error=%q\n",
			topics.Strip(l.Topic), l.Partition, l.Offset, l.OriginTopic, l.OriginPartition, l.OriginOffset, l.Reason,
			l.Consumer, l.DeadAt.UTC().Format(time.RFC3339), l.Envelope, string(l.Key), l.Error)
	}
	c.printf("%d letters", len(recs))
	for _, r := range []string{dlq.ReasonInvalid, dlq.ReasonUndecodable, dlq.ReasonLate} {
		if byReason[r] > 0 {
			c.printf(", %d %s", byReason[r], r)
		}
	}
	c.printf("\n")
	return nil
}

func runDLQ(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("dlq")
	reason := fs.String("reason", "", "only letters with this reason")
	dry := fs.Bool("dry-run", false, "list what would be re-produced")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 2 || pos[0] != "redrive" {
		return usage("usage: streamctl dlq redrive GROUP [--reason R] [--dry-run]")
	}
	if *reason == dlq.ReasonLate {
		return fmt.Errorf("dlq redrive: late letters are never redriven: their window has closed (ADR 0004)")
	}
	recs, err := readLetters(ctx, pos[1])
	if err != nil {
		return err
	}
	cl, err := kafkax.NewClient(kafkax.ProducerOptions()...)
	if err != nil {
		return err
	}
	defer cl.Close()
	n := 0
	for _, r := range recs {
		l, err := dlq.Parse(r)
		if err != nil || l.Reason == dlq.ReasonLate || (*reason != "" && l.Reason != *reason) {
			continue
		}
		n++
		if *dry {
			c.printf("would redrive %s/%d@%d to %s\n", topics.Strip(r.Topic), r.Partition, r.Offset, l.OriginTopic)
			continue
		}
		rec := &kgo.Record{Topic: topics.Topic(l.OriginTopic), Key: l.Key, Value: l.Value,
			Headers: []kgo.RecordHeader{{Key: "sy-redriven-from", Value: []byte(fmt.Sprintf("%s/%d@%d", topics.Strip(r.Topic), r.Partition, r.Offset))}}}
		if err := cl.ProduceSync(ctx, rec).FirstErr(); err != nil {
			return err
		}
	}
	c.printf("dlq redrive: %d letter(s)%s\n", n, map[bool]string{true: " (dry run)", false: " re-produced"}[*dry])
	return nil
}

func runReplay(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("replay")
	group := fs.String("group", "", "the consumer group")
	from := fs.String("from", "", "a broker time (RFC 3339), an offset, or earliest")
	topic := fs.String("topic", "", "only this topic of the group (default: every topic it has offsets on)")
	note := fs.String("note", "", "why (recorded in replay_audit)")
	if _, err := parse(fs, args); err != nil {
		return err
	}
	if *group == "" || *from == "" {
		return usage("usage: streamctl replay --group G --from TIME|OFFSET|earliest [--topic T]")
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	defer cl.Close()
	g := topics.Group(*group)
	desc, err := adm.DescribeGroups(ctx, g)
	if err != nil {
		return err
	}
	if d, ok := desc[g]; ok && len(d.Members) > 0 {
		return fmt.Errorf("replay: group %s has %d active member(s); stop its service first", *group, len(d.Members))
	}
	got, err := adm.FetchOffsets(ctx, g)
	if err != nil {
		return err
	}
	byTopic := map[string]bool{}
	got.Each(func(o kadm.OffsetResponse) { byTopic[o.Topic] = true })
	if *topic != "" {
		byTopic = map[string]bool{topics.Topic(*topic): true}
	}
	if len(byTopic) == 0 {
		return fmt.Errorf("replay: group %s has no committed offsets; give --topic", *group)
	}
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	for t := range byTopic {
		var at map[int32]int64
		switch {
		case *from == "earliest":
			starts, err := adm.ListStartOffsets(ctx, t)
			if err != nil {
				return err
			}
			at = map[int32]int64{}
			starts.Each(func(o kadm.ListedOffset) { at[o.Partition] = o.Offset })
		default:
			if n, err := strconv.ParseInt(*from, 10, 64); err == nil {
				ends, err := kafkax.EndOffsets(ctx, adm, t)
				if err != nil {
					return err
				}
				at = map[int32]int64{}
				for p := range ends[t] {
					at[p] = n
				}
			} else {
				when, err := time.Parse(time.RFC3339, *from)
				if err != nil {
					return usage("--from must be a time (RFC 3339), an offset or earliest")
				}
				at, err = kafkax.OffsetsAt(ctx, adm, t, when)
				if err != nil {
					return err
				}
			}
		}
		offs := kadm.Offsets{}
		for p, o := range at {
			offs.Add(kadm.Offset{Topic: t, Partition: p, At: o, LeaderEpoch: -1, Metadata: "replay"})
		}
		resp, err := adm.CommitOffsets(ctx, g, offs)
		if err == nil {
			err = resp.Error()
		}
		if err != nil {
			return err
		}
		starts := map[string]int64{}
		for p, o := range at {
			starts[strconv.Itoa(int(p))] = o
		}
		if _, err := pool.Exec(ctx, `INSERT INTO replay_audit (group_id, topic, from_spec, start_offsets, note) VALUES ($1, $2, $3, $4, $5)`,
			topics.Strip(g), topics.Strip(t), *from, starts, *note); err != nil {
			return err
		}
		c.printf("replay: %s on %s moved back to %s (%d partitions); recorded in replay_audit\n", topics.Strip(g), topics.Strip(t), *from, len(at))
	}
	return nil
}
