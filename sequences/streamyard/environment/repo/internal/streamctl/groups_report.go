package streamctl

// `streamctl groups report`: every partition of one or more consumer groups in one table, with
// what `groups describe` gives for one group and more: the transactional sink's own offset beside
// Kafka's (ADR 0002), the member holding the partition, the broker time of the last record the
// group read and of the newest record on the partition, and how far apart they are. It reads the
// cluster and sink_offsets only; it never moves an offset.

import (
	"context"
	"encoding/json"
	"fmt"
	"strconv"
	"time"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

func init() {
	extend("groups", "report", "report [GROUP...] [--all] [--topic T] [--json]", runGroupsReport)
}

func runGroupsReport(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("groups report")
	all := fs.Bool("all", false, "every group of this namespace on the cluster, not only deploy/services.yaml's")
	topicFilter := fs.String("topic", "", "only partitions of this topic")
	asJSON := fs.Bool("json", false, "print the report as JSON")
	named, err := parse(fs, args)
	if err != nil {
		return err
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	defer cl.Close()
	refs, err := selectGroups(ctx, c, adm, named, *all)
	if err != nil {
		return err
	}
	pool := openPoolQuietly(ctx)
	if pool != nil {
		defer pool.Close()
	}
	sinks := readSinkOffsets(ctx, pool)

	var views []groupView
	for _, ref := range refs {
		v, err := readGroup(ctx, adm, ref, sinks)
		if err != nil {
			return fmt.Errorf("groups report: %s: %w", topics.Strip(ref.full), err)
		}
		if *topicFilter != "" {
			kept := v.Parts[:0]
			for _, p := range v.Parts {
				if p.Topic == *topicFilter {
					kept = append(kept, p)
				}
			}
			v.Parts = kept
			if len(v.Parts) == 0 && len(named) == 0 {
				continue
			}
		}
		views = append(views, v)
	}
	addReportTimes(ctx, views)

	if *asJSON {
		enc := json.NewEncoder(c.out)
		enc.SetIndent("", "  ")
		return enc.Encode(views)
	}
	for i, v := range views {
		if i > 0 {
			c.printf("\n")
		}
		printGroupReport(c, v)
	}
	if len(views) == 0 {
		c.printf("no consumer groups\n")
	}
	if pool == nil {
		c.printf("(no database: sink_offsets not read)\n")
	}
	return nil
}

// addReportTimes fills in each partition's last-read and newest broker times. The newest record of
// a partition is read once for every group that has offsets on it.
func addReportTimes(ctx context.Context, views []groupView) {
	head := map[string]map[int32]int64{}
	for _, v := range views {
		for _, p := range v.Parts {
			if p.Gone || p.End <= 0 || p.End-1 < p.Start {
				continue
			}
			full := topics.Topic(p.Topic)
			if head[full] == nil {
				head[full] = map[int32]int64{}
			}
			head[full][p.Partition] = p.End - 1
		}
	}
	heads := brokerTimes(ctx, head, 5*time.Second)
	for i := range views {
		last := map[string]map[int32]int64{}
		for _, p := range views[i].Parts {
			if pos := p.Position(); !p.Gone && pos > 0 && pos-1 >= p.Start {
				full := topics.Topic(p.Topic)
				if last[full] == nil {
					last[full] = map[int32]int64{}
				}
				last[full][p.Partition] = pos - 1
			}
		}
		lasts := brokerTimes(ctx, last, 5*time.Second)
		for j := range views[i].Parts {
			p := &views[i].Parts[j]
			full := topics.Topic(p.Topic)
			if t, ok := heads[full][p.Partition]; ok {
				p.Head = &t
			}
			if t, ok := lasts[full][p.Partition]; ok {
				p.LastConsumed = &t
			}
		}
	}
}

func printGroupReport(c *cli, v groupView) {
	svc := ""
	if v.Service != "" {
		svc = " (" + v.Service + ")"
	}
	c.printf("group %s%s: %s, %d member(s)\n", v.Group, svc, v.State, v.Members)
	if len(v.Parts) == 0 {
		c.printf("  no committed offsets and no topics\n")
		return
	}
	c.printf("%-24s %-5s %-10s %-10s %-10s %-10s %-8s %-18s %-21s %-21s %-9s %s\n", "TOPIC", "PART", "COMMITTED", "SINK",
		"LOG START", "END", "LAG", "MEMBER", "LAST READ (broker)", "NEWEST (broker)", "BEHIND", "METADATA")
	var total int64
	for _, p := range v.Parts {
		total += p.Lag()
		end, lag := strconv.FormatInt(p.End, 10), strconv.FormatInt(p.Lag(), 10)
		if p.Gone {
			end, lag = "(gone)", "-"
		}
		behind := "-"
		switch {
		case p.Gone:
		case p.Lag() == 0:
			behind = "0s"
		case p.LastConsumed != nil && p.Head != nil:
			behind = shortDuration(p.Head.Sub(*p.LastConsumed))
		case p.Head != nil:
			behind = "all"
		}
		meta := p.Metadata
		if meta == "" {
			meta = "-"
		}
		if pos := p.Position(); !p.Gone && pos >= 0 && p.Start > pos {
			meta += " (position before the log start)"
		}
		c.printf("%-24s %-5d %-10s %-10s %-10s %-10s %-8s %-18s %-21s %-21s %-9s %s\n", p.Topic, p.Partition,
			offsetText(p.Committed), offsetText(p.Sink), offsetText(p.Start), end, lag, orDash(p.Member),
			timeText(p.LastConsumed), timeText(p.Head), behind, meta)
	}
	c.printf("total lag %d; %d of %d partition(s) behind\n", total, v.Behind(), len(v.Parts))
	for _, p := range v.Parts {
		if p.Sink >= 0 && p.Committed >= 0 && p.Sink != p.Committed {
			c.printf("note: %s/%d: the sink's offset (%d, updated %s) and Kafka's (%d) differ; the sink's is where it resumes\n",
				p.Topic, p.Partition, p.Sink, timeText(p.SinkAt), p.Committed)
		}
	}
}

func offsetText(o int64) string {
	if o < 0 {
		return "-"
	}
	return strconv.FormatInt(o, 10)
}

func timeText(t *time.Time) string {
	if t == nil {
		return "-"
	}
	return t.UTC().Format(time.RFC3339)
}

func orDash(s string) string {
	if s == "" {
		return "-"
	}
	return s
}
