package streamctl

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/internal/sandbox"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/registry"
	"streamyard/pkg/topics"
)

func init() {
	register("schemas", "the registry: schemas list | show SUBJECT [--versions] | id N", runSchemas)
	register("topics", "topics list | describe TOPIC", runTopics)
	register("groups", "consumer groups: groups list [--topic T] | describe GROUP | lag GROUP", runGroups)
}

func runSchemas(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("schemas")
	versions := fs.Bool("versions", false, "show every version, not just the latest")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	reg, err := registry.FromEnv()
	if err != nil {
		return err
	}
	if len(pos) == 0 {
		return usage("usage: streamctl schemas list | show SUBJECT [--versions] | id N")
	}
	switch pos[0] {
	case "list":
		subjects, err := reg.Subjects(ctx)
		if err != nil {
			return err
		}
		sort.Strings(subjects)
		c.printf("%-34s %-9s %-12s %s\n", "SUBJECT", "VERSIONS", "COMPAT", "IDS")
		for _, s := range subjects {
			vs, err := reg.Versions(ctx, s)
			if err != nil {
				return err
			}
			var ids []string
			for _, v := range vs {
				sv, err := reg.Version(ctx, s, v)
				if err != nil {
					return err
				}
				ids = append(ids, strconv.Itoa(sv.ID))
			}
			level, _ := reg.Compatibility(ctx, s)
			c.printf("%-34s %-9d %-12s %s\n", s, len(vs), level, strings.Join(ids, ","))
		}
	case "show":
		if len(pos) != 2 {
			return usage("usage: streamctl schemas show SUBJECT [--versions]")
		}
		subject := pos[1]
		vs, err := reg.Versions(ctx, subject)
		if err != nil {
			return err
		}
		level, _ := reg.Compatibility(ctx, subject)
		c.printf("subject %s, compatibility %s, versions %v\n", subject, level, vs)
		if !*versions && len(vs) > 0 {
			vs = vs[len(vs)-1:]
		}
		for _, v := range vs {
			sv, err := reg.Version(ctx, subject, v)
			if err != nil {
				return err
			}
			c.printf("\n--- version %d (id %d)\n%s\n", sv.Version, sv.ID, pretty(sv.Schema))
		}
	case "id":
		if len(pos) != 2 {
			return usage("usage: streamctl schemas id N")
		}
		id, err := strconv.Atoi(pos[1])
		if err != nil {
			return usage("schema ids are numbers")
		}
		text, err := reg.SchemaByID(ctx, id)
		if err != nil {
			return err
		}
		svs, err := reg.SubjectsOfID(ctx, id)
		if err != nil {
			return err
		}
		for _, sv := range svs {
			c.printf("id %d is %s version %d\n", id, sv.Subject, sv.Version)
		}
		c.printf("%s\n", pretty(text))
	default:
		return usage("unknown schemas command %q", pos[0])
	}
	return nil
}

func pretty(schema string) string {
	var v any
	if err := json.Unmarshal([]byte(schema), &v); err != nil {
		return schema
	}
	out, _ := json.MarshalIndent(v, "", "  ")
	return string(out)
}

func runTopics(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("topics"), args)
	if err != nil {
		return err
	}
	if len(pos) == 0 {
		return usage("usage: streamctl topics list | describe TOPIC")
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	defer cl.Close()
	switch pos[0] {
	case "list":
		live, err := adm.ListTopics(ctx)
		if err != nil {
			return err
		}
		names := live.Names()
		sort.Strings(names)
		ends, err := kafkax.EndOffsets(ctx, adm, names...)
		if err != nil {
			return err
		}
		c.printf("%-38s %-10s %s\n", "TOPIC", "PARTITIONS", "RECORDS")
		for _, n := range names {
			var total int64
			for _, e := range ends[n] {
				total += e
			}
			c.printf("%-38s %-10d %d\n", n, len(live[n].Partitions), total)
		}
	case "describe":
		if len(pos) != 2 {
			return usage("usage: streamctl topics describe TOPIC")
		}
		topic := topics.Topic(pos[1])
		cfgs, err := adm.DescribeTopicConfigs(ctx, topic)
		if err != nil {
			return err
		}
		rc, err := cfgs.On(topic, nil)
		if err != nil {
			return err
		}
		if rc.Err != nil {
			return fmt.Errorf("topics: %s: %w", topic, rc.Err)
		}
		ends, err := kafkax.EndOffsets(ctx, adm, topic)
		if err != nil {
			return err
		}
		starts, err := adm.ListStartOffsets(ctx, topic)
		if err != nil {
			return err
		}
		c.printf("topic %s\n", topic)
		if pool, err := pg.Open(ctx, 1); err == nil {
			var owner string
			if pool.QueryRow(ctx, `SELECT owner FROM topic_owners WHERE topic = $1`, topics.Strip(topic)).Scan(&owner) == nil {
				c.printf("owner %s\n", owner)
			}
			pool.Close()
		}
		c.printf("configs (set on the topic):\n")
		for _, kv := range rc.Configs {
			if kv.Source == 1 && kv.Value != nil {
				c.printf("  %s = %s\n", kv.Key, *kv.Value)
			}
		}
		parts := make([]int32, 0, len(ends[topic]))
		for p := range ends[topic] {
			parts = append(parts, p)
		}
		sort.Slice(parts, func(i, j int) bool { return parts[i] < parts[j] })
		c.printf("%-10s %-12s %s\n", "PARTITION", "START", "END")
		for _, p := range parts {
			s, _ := starts.Lookup(topic, p)
			c.printf("%-10d %-12d %d\n", p, s.Offset, ends[topic][p])
		}
	default:
		return usage("unknown topics command %q", pos[0])
	}
	return nil
}

func runGroups(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("groups")
	topicFilter := fs.String("topic", "", "only groups with offsets on this topic")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) == 0 {
		return usage("usage: streamctl groups list [--topic T] | describe GROUP | lag GROUP")
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	defer cl.Close()
	switch pos[0] {
	case "list":
		listed, err := adm.ListGroups(ctx)
		if err != nil {
			return err
		}
		names := listed.Groups()
		sort.Strings(names)
		ns := topics.Namespace()
		c.printf("%-30s %-12s %-8s %s\n", "GROUP", "STATE", "MEMBERS", "TOPICS (LAG)")
		for _, g := range names {
			if (ns == "" && sandbox.IsNamespaced(g)) || (ns != "" && !strings.HasPrefix(g, ns+".")) {
				continue
			}
			lag, state, members, err := groupLag(ctx, adm, g)
			if err != nil {
				return err
			}
			var parts []string
			match := *topicFilter == ""
			for t, l := range lag {
				if t == topics.Topic(*topicFilter) {
					match = true
				}
				parts = append(parts, fmt.Sprintf("%s (%d)", topics.Strip(t), l))
			}
			if !match {
				continue
			}
			sort.Strings(parts)
			c.printf("%-30s %-12s %-8d %s\n", topics.Strip(g), state, members, strings.Join(parts, ", "))
		}
	case "describe", "lag":
		if len(pos) != 2 {
			return usage("usage: streamctl groups %s GROUP", pos[0])
		}
		return describeGroup(ctx, c, adm, topics.Group(pos[1]), pos[0] == "describe")
	default:
		return usage("unknown groups command %q", pos[0])
	}
	return nil
}

func groupLag(ctx context.Context, adm *kadm.Client, group string) (map[string]int64, string, int, error) {
	desc, err := adm.DescribeGroups(ctx, group)
	if err != nil {
		return nil, "", 0, err
	}
	state, members := "", 0
	if d, ok := desc[group]; ok {
		state, members = d.State, len(d.Members)
	}
	got, err := adm.FetchOffsets(ctx, group)
	if err != nil {
		return nil, "", 0, err
	}
	var ts []string
	seen := map[string]bool{}
	got.Each(func(o kadm.OffsetResponse) {
		if !seen[o.Topic] {
			seen[o.Topic] = true
			ts = append(ts, o.Topic)
		}
	})
	lag := map[string]int64{}
	if len(ts) == 0 {
		return lag, state, members, nil
	}
	ends, err := kafkax.EndOffsets(ctx, adm, ts...)
	if err != nil {
		// A topic the group has offsets on may be gone.
		ends = map[string]map[int32]int64{}
	}
	got.Each(func(o kadm.OffsetResponse) {
		if end, ok := ends[o.Topic][o.Partition]; ok && o.At >= 0 {
			lag[o.Topic] += end - o.At
		}
	})
	return lag, state, members, nil
}

func describeGroup(ctx context.Context, c *cli, adm *kadm.Client, group string, detail bool) error {
	desc, err := adm.DescribeGroups(ctx, group)
	if err != nil {
		return err
	}
	if d, ok := desc[group]; ok {
		c.printf("group %s: state %s, %d member(s)\n", topics.Strip(group), d.State, len(d.Members))
		for _, m := range d.Members {
			c.printf("  member %s (%s, %s)\n", m.MemberID, m.ClientID, m.ClientHost)
		}
	}
	got, err := adm.FetchOffsets(ctx, group)
	if err != nil {
		return err
	}
	type row struct {
		topic     string
		partition int32
		at        int64
		meta      string
	}
	var rows []row
	var ts []string
	seen := map[string]bool{}
	got.Each(func(o kadm.OffsetResponse) {
		rows = append(rows, row{o.Topic, o.Partition, o.At, o.Metadata})
		if !seen[o.Topic] {
			seen[o.Topic] = true
			ts = append(ts, o.Topic)
		}
	})
	if len(rows) == 0 {
		c.printf("no committed offsets\n")
		return nil
	}
	sort.Slice(rows, func(i, j int) bool {
		if rows[i].topic != rows[j].topic {
			return rows[i].topic < rows[j].topic
		}
		return rows[i].partition < rows[j].partition
	})
	ends, _ := kafkax.EndOffsets(ctx, adm, ts...)
	var total int64
	header := fmt.Sprintf("%-24s %-9s %-11s %-11s %-8s", "TOPIC", "PARTITION", "COMMITTED", "END", "LAG")
	if detail {
		header += " LAST CONSUMED (broker time)  METADATA"
	}
	c.printf("%s\n", header)
	for _, r := range rows {
		end, ok := ends[r.topic][r.partition]
		lagText := "-"
		endText := "(gone)"
		if ok {
			endText = strconv.FormatInt(end, 10)
			lagText = strconv.FormatInt(end-r.at, 10)
			total += end - r.at
		}
		line := fmt.Sprintf("%-24s %-9d %-11d %-11s %-8s", topics.Strip(r.topic), r.partition, r.at, endText, lagText)
		if detail {
			when := "-"
			if ok && r.at > 0 {
				if t, err := recordTime(ctx, r.topic, r.partition, r.at-1); err == nil {
					when = t.UTC().Format(time.RFC3339)
				}
			}
			line += fmt.Sprintf(" %-28s %s", when, r.meta)
		}
		c.printf("%s\n", line)
	}
	c.printf("total lag %d\n", total)
	return nil
}

// recordTime returns the broker timestamp of one record.
func recordTime(ctx context.Context, topic string, partition int32, offset int64) (time.Time, error) {
	cl, err := kafkax.NewClient(kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: {partition: kgo.NewOffset().At(offset)}}),
		kgo.FetchMaxBytes(1<<20), kgo.FetchMaxPartitionBytes(1<<20))
	if err != nil {
		return time.Time{}, err
	}
	defer cl.Close()
	pctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	for {
		fs := cl.PollFetches(pctx)
		if pctx.Err() != nil {
			return time.Time{}, pctx.Err()
		}
		for _, r := range fs.Records() {
			if r.Offset == offset {
				return r.Timestamp, nil
			}
		}
	}
}
