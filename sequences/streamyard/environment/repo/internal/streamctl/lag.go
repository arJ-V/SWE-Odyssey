package streamctl

// `streamctl lag`: how far behind the consumer groups are, in records and in broker time. Once
// (the default), over a window (--watch: rates, and partitions that did not move), or until the
// groups have caught up (--wait, for scripts and graders that need a consumer to finish).
//
// The positions it reads are shared with `groups report` (groups_report.go): per partition the
// group's committed offset, the transactional sink's own offset when the group has one
// (sink_offsets, ADR 0002), the log's start and end, and the member that holds it.

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/internal/sandbox"
	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/topics"
)

func init() {
	register("lag", "lag [GROUP...] [--all] [--watch D] [--wait D [--max N]]: how far behind the service groups are", runLag)
}

// partPos is one partition as a group sees it. Offsets are -1 when unknown.
type partPos struct {
	Topic        string     `json:"topic"`
	Partition    int32      `json:"partition"`
	Committed    int64      `json:"committed"`
	Sink         int64      `json:"sink_offset"`
	SinkAt       *time.Time `json:"sink_updated_at,omitempty"`
	Start        int64      `json:"log_start"`
	End          int64      `json:"end"`
	Gone         bool       `json:"gone,omitempty"`
	Member       string     `json:"member,omitempty"` // the start of the member id, as groups describe lists it
	Metadata     string     `json:"metadata,omitempty"`
	LastConsumed *time.Time `json:"last_consumed,omitempty"`
	Head         *time.Time `json:"head,omitempty"`
}

// Position is the next offset the group reads: the further of its committed offset and its
// sink's own offset. A TxSink seeks to its sink_offsets row on assignment and commits to Kafka
// only afterwards, so either may be ahead. Without either, the group starts at the log start.
func (p partPos) Position() int64 {
	pos := max(p.Committed, p.Sink)
	if pos < 0 {
		return p.Start
	}
	return pos
}

// Lag is how many offsets the group has still to read on the partition.
func (p partPos) Lag() int64 {
	if p.Gone || p.End < 0 {
		return 0
	}
	return max(p.End-p.Position(), 0)
}

// groupView is a consumer group and its partitions, sorted by topic and partition.
type groupView struct {
	Group   string    `json:"group"`
	Service string    `json:"service,omitempty"`
	State   string    `json:"state"`
	Members int       `json:"members"`
	Parts   []partPos `json:"partitions"`
}

// Lag is the group's total lag.
func (g groupView) Lag() int64 {
	var n int64
	for _, p := range g.Parts {
		n += p.Lag()
	}
	return n
}

// Behind counts the partitions with lag.
func (g groupView) Behind() int {
	n := 0
	for _, p := range g.Parts {
		if p.Lag() > 0 {
			n++
		}
	}
	return n
}

// groupRef is a group to read: its full name (with the namespace) and its service, if any.
type groupRef struct {
	full    string
	service string
	topics  []string // the service's topics, full names
}

// selectGroups returns the groups a command reads: the ones named (logical names), every group of
// deploy/services.yaml (the default), or with all every group of this namespace on the cluster.
func selectGroups(ctx context.Context, c *cli, adm *kadm.Client, named []string, all bool) ([]groupRef, error) {
	root := c.repo()
	svcs, err := topics.LoadServices(root)
	if err != nil {
		return nil, err
	}
	byGroup := map[string]groupRef{}
	for _, s := range svcs.Services {
		if s.Group == "" {
			continue
		}
		ref := groupRef{full: topics.Group(s.Group), service: s.Name}
		names := s.Topics
		if s.TopicsFrom == dlq.RegistryPath {
			if reg, err := dlq.LoadRegistry(root); err == nil {
				names = reg.TopicNames()
			}
		}
		for _, t := range names {
			ref.topics = append(ref.topics, topics.Topic(t))
		}
		byGroup[ref.full] = ref
	}
	var out []groupRef
	switch {
	case len(named) > 0:
		for _, n := range named {
			full := topics.Group(n)
			ref, ok := byGroup[full]
			if !ok {
				ref = groupRef{full: full}
			}
			out = append(out, ref)
		}
	case all:
		listed, err := adm.ListGroups(ctx)
		if err != nil {
			return nil, err
		}
		ns := topics.Namespace()
		seen := map[string]bool{}
		for _, g := range listed.Groups() {
			if (ns == "" && sandbox.IsNamespaced(g)) || (ns != "" && !strings.HasPrefix(g, ns+".")) {
				continue
			}
			ref, ok := byGroup[g]
			if !ok {
				ref = groupRef{full: g}
			}
			seen[g] = true
			out = append(out, ref)
		}
		for g, ref := range byGroup {
			if !seen[g] {
				out = append(out, ref)
			}
		}
	default:
		for _, s := range svcs.Services {
			if s.Group != "" {
				out = append(out, byGroup[topics.Group(s.Group)])
			}
		}
	}
	if all {
		sort.Slice(out, func(i, j int) bool { return out[i].full < out[j].full })
	}
	return out, nil
}

// sinkKey is a row of sink_offsets.
type sinkKey struct {
	group, topic string
	partition    int32
}

type sinkRow struct {
	next int64
	at   time.Time
}

// readSinkOffsets reads sink_offsets, or returns nil when the database cannot be reached (the
// commands then show Kafka's offsets alone and say so).
func readSinkOffsets(ctx context.Context, pool *pgxpool.Pool) map[sinkKey]sinkRow {
	if pool == nil {
		return nil
	}
	rows, err := pool.Query(ctx, `SELECT group_id, topic, partition, next_offset, updated_at FROM sink_offsets`)
	if err != nil {
		return nil
	}
	defer rows.Close()
	out := map[sinkKey]sinkRow{}
	for rows.Next() {
		var k sinkKey
		var r sinkRow
		if err := rows.Scan(&k.group, &k.topic, &k.partition, &r.next, &r.at); err != nil {
			return nil
		}
		out[k] = r
	}
	if rows.Err() != nil {
		return nil
	}
	return out
}

// openPoolQuietly opens a small pool for the details a cluster command adds from the database, or
// returns nil.
func openPoolQuietly(ctx context.Context) *pgxpool.Pool {
	pctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	pool, err := pg.Open(pctx, 1)
	if err != nil {
		return nil
	}
	return pool
}

// readGroup reads one group's state, members, offsets and the logs of its topics: the topics it
// has offsets on, the ones its members hold and its service's own.
func readGroup(ctx context.Context, adm *kadm.Client, ref groupRef, sinks map[sinkKey]sinkRow) (groupView, error) {
	g := groupView{Group: topics.Strip(ref.full), Service: ref.service, State: "Dead"}
	type tp struct {
		topic string
		part  int32
	}
	parts := map[tp]*partPos{}
	get := func(t string, p int32) *partPos {
		k := tp{t, p}
		if parts[k] == nil {
			parts[k] = &partPos{Topic: t, Partition: p, Committed: -1, Sink: -1, Start: -1, End: -1}
		}
		return parts[k]
	}
	desc, err := adm.DescribeGroups(ctx, ref.full)
	if err != nil {
		return g, err
	}
	if d, ok := desc[ref.full]; ok && d.Err == nil {
		if d.State != "" {
			g.State = d.State
		}
		g.Members = len(d.Members)
		for _, m := range d.Members {
			if ca, ok := m.Assigned.AsConsumer(); ok {
				for _, t := range ca.Topics {
					for _, p := range t.Partitions {
						get(t.Topic, p).Member = shortMember(m.MemberID)
					}
				}
			}
		}
	}
	committed, err := adm.FetchOffsets(ctx, ref.full)
	if err != nil {
		return g, err
	}
	committed.Each(func(o kadm.OffsetResponse) {
		if o.Err != nil {
			return
		}
		p := get(o.Topic, o.Partition)
		p.Committed, p.Metadata = o.At, o.Metadata
	})
	want := map[string]bool{}
	for k := range parts {
		want[k.topic] = true
	}
	for _, t := range ref.topics {
		want[t] = true
	}
	names := make([]string, 0, len(want))
	for t := range want {
		names = append(names, t)
	}
	sort.Strings(names)
	if len(names) > 0 {
		ends, err := adm.ListEndOffsets(ctx, names...)
		if err != nil {
			return g, err
		}
		starts, _ := adm.ListStartOffsets(ctx, names...)
		live := map[string]bool{}
		ends.Each(func(o kadm.ListedOffset) {
			if o.Err != nil || o.Partition < 0 {
				return
			}
			live[o.Topic] = true
			p := get(o.Topic, o.Partition)
			p.End = o.Offset
			if s, ok := starts.Lookup(o.Topic, o.Partition); ok && s.Err == nil {
				p.Start = s.Offset
			}
		})
		for _, p := range parts {
			if !live[p.Topic] {
				p.Gone = true
			}
		}
	}
	for _, p := range parts {
		if r, ok := sinks[sinkKey{ref.full, p.Topic, p.Partition}]; ok {
			p.Sink = r.next
			at := r.at
			p.SinkAt = &at
		}
	}
	for _, p := range parts {
		p.Topic = topics.Strip(p.Topic)
		g.Parts = append(g.Parts, *p)
	}
	sort.Slice(g.Parts, func(i, j int) bool {
		if g.Parts[i].Topic != g.Parts[j].Topic {
			return g.Parts[i].Topic < g.Parts[j].Topic
		}
		return g.Parts[i].Partition < g.Parts[j].Partition
	})
	return g, nil
}

// shortMember is the start of a member id: enough to tell the members `groups describe` lists
// apart in a table.
func shortMember(id string) string {
	if r := []rune(id); len(r) > 16 {
		return string(r[:16])
	}
	return id
}

// brokerTimes returns, per topic and partition, the broker timestamp of the first record at or
// after the offset asked for. A partition whose record does not arrive within the timeout (a
// compacted-away tail, a transaction marker) is left out.
func brokerTimes(ctx context.Context, at map[string]map[int32]int64, timeout time.Duration) map[string]map[int32]time.Time {
	out := map[string]map[int32]time.Time{}
	assign := map[string]map[int32]kgo.Offset{}
	want := 0
	for t, ps := range at {
		for p, o := range ps {
			if o < 0 {
				continue
			}
			if assign[t] == nil {
				assign[t] = map[int32]kgo.Offset{}
			}
			assign[t][p] = kgo.NewOffset().At(o)
			want++
		}
	}
	if want == 0 {
		return out
	}
	cl, err := kafkax.NewClient(kgo.ConsumePartitions(assign), kgo.FetchMaxPartitionBytes(256<<10), kgo.FetchMaxBytes(8<<20))
	if err != nil {
		return out
	}
	defer cl.Close()
	pctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	for want > 0 && pctx.Err() == nil {
		fs := cl.PollFetches(pctx)
		fs.EachRecord(func(r *kgo.Record) {
			if r.Offset < at[r.Topic][r.Partition] {
				return
			}
			if _, done := out[r.Topic][r.Partition]; done {
				return
			}
			if out[r.Topic] == nil {
				out[r.Topic] = map[int32]time.Time{}
			}
			out[r.Topic][r.Partition] = r.Timestamp.UTC()
			want--
			cl.PauseFetchPartitions(map[string][]int32{r.Topic: {r.Partition}})
		})
	}
	return out
}

// lagRow is one group in lag's table.
type lagRow struct {
	view    groupView
	oldest  time.Time // broker time of the oldest record not yet read, on any partition
	newest  time.Time // broker time of the newest record of a partition with lag
	readErr error
}

// lagRows reads every group once, with the broker times of its backlog when times is true.
func lagRows(ctx context.Context, adm *kadm.Client, refs []groupRef, sinks map[sinkKey]sinkRow, times bool) []lagRow {
	rows := make([]lagRow, 0, len(refs))
	for _, ref := range refs {
		v, err := readGroup(ctx, adm, ref, sinks)
		row := lagRow{view: v, readErr: err}
		if err == nil && times && v.Lag() > 0 {
			from := map[string]map[int32]int64{}
			head := map[string]map[int32]int64{}
			for _, p := range v.Parts {
				if p.Lag() == 0 {
					continue
				}
				full := topics.Topic(p.Topic)
				if from[full] == nil {
					from[full], head[full] = map[int32]int64{}, map[int32]int64{}
				}
				from[full][p.Partition] = max(p.Position(), p.Start)
				head[full][p.Partition] = p.End - 1
			}
			for _, ps := range brokerTimes(ctx, from, 5*time.Second) {
				for _, t := range ps {
					if row.oldest.IsZero() || t.Before(row.oldest) {
						row.oldest = t
					}
				}
			}
			for _, ps := range brokerTimes(ctx, head, 5*time.Second) {
				for _, t := range ps {
					if t.After(row.newest) {
						row.newest = t
					}
				}
			}
		}
		rows = append(rows, row)
	}
	return rows
}

func runLag(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("lag")
	watch := fs.Duration("watch", 0, "sample twice this far apart and show rates (10s, 1m)")
	wait := fs.Duration("wait", 0, "poll until every group's lag is at most --max; exit 1 if it is not within this long")
	maxLag := fs.Int64("max", 0, "with --wait: the lag that counts as caught up")
	all := fs.Bool("all", false, "every group of this namespace on the cluster, not only deploy/services.yaml's")
	named, err := parse(fs, args)
	if err != nil {
		return err
	}
	if *watch > 0 && *wait > 0 {
		return usage("give --watch or --wait, not both")
	}
	if *watch < 0 || *wait < 0 || *maxLag < 0 {
		return usage("--watch, --wait and --max cannot be negative")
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
	if len(refs) == 0 {
		c.printf("no consumer groups\n")
		return nil
	}
	pool := openPoolQuietly(ctx)
	if pool != nil {
		defer pool.Close()
	}
	sample := func(times bool) []lagRow {
		return lagRows(ctx, adm, refs, readSinkOffsets(ctx, pool), times)
	}
	switch {
	case *wait > 0:
		return waitForLag(ctx, c, sample, *wait, *maxLag)
	case *watch > 0:
		a := sample(false)
		t0 := time.Now()
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(*watch):
		}
		b := sample(false)
		printLagRates(c, a, b, time.Since(t0))
	default:
		printLagTable(c, sample(true))
	}
	if pool == nil {
		c.printf("(no database: transactional sinks' own offsets not read; lag is from Kafka's committed offsets)\n")
	}
	return nil
}

func lagState(r lagRow) string {
	if r.readErr != nil {
		return "error"
	}
	return r.view.State
}

func printLagTable(c *cli, rows []lagRow) {
	c.printf("%-16s %-22s %-12s %-8s %-10s %-9s %-22s %s\n", "SERVICE", "GROUP", "STATE", "MEMBERS", "LAG", "BEHIND", "OLDEST UNREAD (broker)", "BACKLOG SPAN")
	var total int64
	for _, r := range rows {
		svc := r.view.Service
		if svc == "" {
			svc = "-"
		}
		if r.readErr != nil {
			c.printf("%-16s %-22s %s: %v\n", svc, r.view.Group, lagState(r), r.readErr)
			continue
		}
		oldest, span := "-", "-"
		if !r.oldest.IsZero() {
			oldest = r.oldest.Format(time.RFC3339)
			if !r.newest.IsZero() {
				span = shortDuration(r.newest.Sub(r.oldest))
			}
		}
		lag := r.view.Lag()
		total += lag
		c.printf("%-16s %-22s %-12s %-8d %-10d %-9s %-22s %s\n", svc, r.view.Group, lagState(r), r.view.Members, lag,
			fmt.Sprintf("%d/%d", r.view.Behind(), len(r.view.Parts)), oldest, span)
	}
	c.printf("total lag %d\n", total)
}

// printLagRates compares two samples: what each group read and what was written meanwhile, and
// the partitions with lag whose position did not move.
func printLagRates(c *cli, a, b []lagRow, took time.Duration) {
	secs := took.Seconds()
	c.printf("over %s:\n", shortDuration(took))
	c.printf("%-22s %-10s %-10s %-11s %-11s %-10s %s\n", "GROUP", "LAG BEFORE", "LAG AFTER", "READ/s", "WRITTEN/s", "ETA", "NOT MOVING")
	before := map[string]groupView{}
	for _, r := range a {
		before[r.view.Group] = r.view
	}
	for _, r := range b {
		if r.readErr != nil {
			c.printf("%-22s error: %v\n", r.view.Group, r.readErr)
			continue
		}
		prev := before[r.view.Group]
		was := map[string]partPos{}
		for _, p := range prev.Parts {
			was[fmt.Sprintf("%s/%d", p.Topic, p.Partition)] = p
		}
		var read, written int64
		var stuck []string
		for _, p := range r.view.Parts {
			key := fmt.Sprintf("%s/%d", p.Topic, p.Partition)
			q, ok := was[key]
			if !ok {
				continue
			}
			read += max(p.Position()-q.Position(), 0)
			if p.End >= 0 && q.End >= 0 {
				written += max(p.End-q.End, 0)
			}
			if p.Lag() > 0 && p.Position() == q.Position() {
				stuck = append(stuck, key)
			}
		}
		readRate, writeRate := float64(read)/secs, float64(written)/secs
		eta := "-"
		if lag := r.view.Lag(); lag > 0 {
			if net := readRate - writeRate; net > 0 {
				eta = shortDuration(time.Duration(float64(lag) / net * float64(time.Second)))
			} else {
				eta = "never"
			}
		}
		notMoving := "-"
		if len(stuck) > 0 {
			notMoving = strings.Join(stuck, " ")
		}
		c.printf("%-22s %-10d %-10d %-11.1f %-11.1f %-10s %s\n", r.view.Group, prev.Lag(), r.view.Lag(), readRate, writeRate, eta, notMoving)
	}
}

// waitForLag polls every two seconds until every group is within maxLag, then prints the table.
func waitForLag(ctx context.Context, c *cli, sample func(bool) []lagRow, wait time.Duration, maxLag int64) error {
	deadline := time.Now().Add(wait)
	for {
		rows := sample(false)
		var behind []string
		for _, r := range rows {
			if r.readErr != nil {
				behind = append(behind, r.view.Group+" (unreadable)")
				continue
			}
			if r.view.Lag() > maxLag {
				behind = append(behind, fmt.Sprintf("%s (%d)", r.view.Group, r.view.Lag()))
			}
		}
		if len(behind) == 0 {
			printLagTable(c, rows)
			c.printf("lag: caught up (at most %d behind)\n", maxLag)
			return nil
		}
		if !time.Now().Before(deadline) {
			printLagTable(c, rows)
			return fmt.Errorf("lag: still behind after %s: %s", wait, strings.Join(behind, ", "))
		}
		select {
		case <-ctx.Done():
			return errors.Join(ctx.Err(), fmt.Errorf("lag: interrupted; behind: %s", strings.Join(behind, ", ")))
		case <-time.After(min(2*time.Second, time.Until(deadline))):
		}
	}
}

// shortDuration renders a duration as people read lag: 45s, 12m30s, 3h05m, 2d04h.
func shortDuration(d time.Duration) string {
	if d < 0 {
		return "-" + shortDuration(-d)
	}
	switch {
	case d < time.Minute:
		return fmt.Sprintf("%ds", int(d.Round(time.Second).Seconds()))
	case d < time.Hour:
		d = d.Round(time.Second)
		return fmt.Sprintf("%dm%02ds", int(d/time.Minute), int(d%time.Minute/time.Second))
	case d < 48*time.Hour:
		d = d.Round(time.Minute)
		return fmt.Sprintf("%dh%02dm", int(d/time.Hour), int(d%time.Hour/time.Minute))
	default:
		d = d.Round(time.Hour)
		return fmt.Sprintf("%dd%02dh", int(d/(24*time.Hour)), int(d%(24*time.Hour)/time.Hour))
	}
}
