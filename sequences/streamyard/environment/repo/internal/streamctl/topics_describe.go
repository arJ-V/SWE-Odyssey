package streamctl

// `streamctl topics show TOPIC`: one topic in full. `topics describe` prints the configs set on
// the topic and its offsets; show adds what a retention, compaction or ownership question needs:
// the declaration in topics/topics.yaml (or deploy/dlq.yaml) and where the live configs differ
// from it, every relevant config with where its value comes from, the cleanup policy in words,
// the partitions with their replicas, size on disk and the broker times of their first and last
// records, and the groups that have offsets on it.

import (
	"context"
	"fmt"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"

	"streamyard/internal/sandbox"
	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

func init() {
	extend("topics", "show", "show TOPIC [--all-configs]", runTopicsShow)
}

// keyConfigs are shown for every topic; the compaction ones are added for a compacted topic.
var (
	keyConfigs = []string{"cleanup.policy", "retention.ms", "retention.bytes", "segment.bytes", "segment.ms",
		"max.message.bytes", "message.timestamp.type", "compression.type", "min.insync.replicas"}
	compactionConfigs = []string{"min.cleanable.dirty.ratio", "min.compaction.lag.ms", "max.compaction.lag.ms", "delete.retention.ms"}
)

// configSource names where a config's value comes from (the DescribeConfigs source codes).
func configSource(code int8) string {
	switch code {
	case 1:
		return "topic"
	case 2, 3:
		return "broker (dynamic)"
	case 4:
		return "broker"
	case 5:
		return "default"
	}
	return "unknown"
}

// declaration is what the repository says about a topic.
type declaration struct {
	where   string            // the file that declares it, "" if none
	text    string            // one line about it
	configs map[string]string // the configs deploy keeps on it (managed topics only)
	retired string
}

func declare(root, name string) declaration {
	cat, err := topics.Load(root)
	if err != nil {
		return declaration{text: "topics/topics.yaml unreadable: " + err.Error()}
	}
	if spec, ok := cat.Lookup(name); ok {
		d := declaration{where: topics.Path}
		var parts []string
		parts = append(parts, fmt.Sprintf("%d partitions", spec.Partitions))
		if spec.Key != "" {
			parts = append(parts, "key "+spec.Key)
		}
		switch {
		case spec.ValueSubject != "":
			parts = append(parts, "value "+spec.ValueSubject)
		case spec.Format != "":
			parts = append(parts, "format "+spec.Format)
		}
		if spec.Owner != "" {
			parts = append(parts, "owner "+spec.Owner)
		}
		if spec.IsManaged() {
			parts = append(parts, "managed by deploy")
			d.configs = cat.EffectiveConfigs(spec)
		} else {
			parts = append(parts, "not managed (another team's topic: deploy only checks it exists)")
		}
		d.text = strings.Join(parts, ", ")
		if spec.Doc != "" {
			d.text += "\n            " + spec.Doc
		}
		return d
	}
	for _, r := range cat.Retired {
		if r.Name == name {
			d := declaration{where: topics.Path, retired: r.Retired}
			d.text = "retired " + r.Retired
			if r.Note != "" {
				d.text += ": " + r.Note
			}
			return d
		}
	}
	if strings.HasPrefix(name, topics.DLQPrefix) {
		if reg, err := dlq.LoadRegistry(root); err == nil {
			group := strings.TrimPrefix(name, topics.DLQPrefix)
			for _, e := range reg.Topics {
				if e.Group == group {
					d := declaration{where: dlq.RegistryPath, configs: cat.Defaults}
					d.text = "dead-letter topic of group " + group
					if e.Owner != "" {
						d.text += ", owner " + e.Owner
					}
					if e.Retired {
						d.text += ", retired (kept so its letters stay indexed)"
					}
					return d
				}
			}
		}
	}
	return declaration{text: "not declared in " + topics.Path + " or " + dlq.RegistryPath}
}

func runTopicsShow(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("topics show")
	allConfigs := fs.Bool("all-configs", false, "every config the broker reports, not only the ones that matter here")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 1 {
		return usage("usage: streamctl topics show TOPIC [--all-configs]")
	}
	logical := topics.Strip(pos[0])
	full := topics.Topic(logical)
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	defer cl.Close()

	meta, err := adm.Metadata(ctx, full)
	if err != nil {
		return err
	}
	td, ok := meta.Topics[full]
	if !ok || td.Err != nil {
		d := declare(c.repo(), logical)
		c.printf("topic %s: not on the cluster\n", full)
		c.printf("repository  %s\n", d.text)
		return errQuiet
	}

	c.printf("topic %s\n", full)
	d := declare(c.repo(), logical)
	if d.where != "" {
		c.printf("declared    %s: %s\n", d.where, d.text)
	} else {
		c.printf("declared    %s\n", d.text)
	}

	cfgs, err := adm.DescribeTopicConfigs(ctx, full)
	if err != nil {
		return err
	}
	rc, err := cfgs.On(full, nil)
	if err != nil {
		return err
	}
	if rc.Err != nil {
		return fmt.Errorf("topics show: %s: %w", full, rc.Err)
	}
	live := map[string]kadm.Config{}
	for _, kv := range rc.Configs {
		live[kv.Key] = kv
	}
	value := func(k string) (string, bool) {
		kv, ok := live[k]
		if !ok || kv.Value == nil {
			return "", false
		}
		return *kv.Value, true
	}
	policy, _ := value("cleanup.policy")
	c.printf("cleanup     %s\n", describeCleanup(policy, value))

	show := map[string]bool{}
	for _, k := range keyConfigs {
		show[k] = true
	}
	if strings.Contains(policy, "compact") {
		for _, k := range compactionConfigs {
			show[k] = true
		}
	}
	for k := range d.configs {
		show[k] = true
	}
	keys := make([]string, 0, len(live))
	for k, kv := range live {
		if *allConfigs || show[k] || int8(kv.Source) == 1 {
			keys = append(keys, k)
		}
	}
	sort.Strings(keys)
	kw, vw := len("KEY"), len("VALUE")
	for _, k := range keys {
		kw = max(kw, len(k))
		if v := live[k].Value; v != nil {
			vw = max(vw, len(*v))
		}
	}
	c.printf("configs\n")
	c.printf("  %-*s %-*s %-16s %s\n", kw, "KEY", vw, "VALUE", "FROM", "DECLARED")
	var drift []string
	for _, k := range keys {
		kv := live[k]
		v := "-"
		if kv.Sensitive {
			v = "(sensitive)"
		} else if kv.Value != nil {
			v = *kv.Value
		}
		decl := "-"
		if want, ok := d.configs[k]; ok {
			decl = want
			if kv.Value != nil && *kv.Value != want {
				drift = append(drift, fmt.Sprintf("%s is %s on the cluster, %s in %s", k, *kv.Value, want, d.where))
			}
		}
		c.printf("  %-*s %-*s %-16s %s\n", kw, k, vw, v, configSource(int8(kv.Source)), decl)
	}
	for k, want := range d.configs {
		if _, ok := live[k]; !ok {
			drift = append(drift, fmt.Sprintf("%s is declared (%s) but the broker does not report it", k, want))
		}
	}
	sort.Strings(drift)
	if len(drift) == 0 && d.configs != nil {
		c.printf("drift       none: the declared configs are what the topic has\n")
	}
	for _, x := range drift {
		c.printf("drift       %s\n", x)
	}

	if err := showPartitions(ctx, c, adm, full, td, strings.Contains(policy, "compact")); err != nil {
		return err
	}
	return showTopicGroups(ctx, c, adm, full)
}

// describeCleanup says in words what the cleanup configs do to old records.
func describeCleanup(policy string, value func(string) (string, bool)) string {
	var parts []string
	if strings.Contains(policy, "delete") || policy == "" {
		ms, _ := value("retention.ms")
		bytes, _ := value("retention.bytes")
		keep := "records are kept forever"
		switch {
		case ms != "" && ms != "-1" && bytes != "" && bytes != "-1":
			keep = fmt.Sprintf("records are deleted after %s or past %s per partition, whichever comes first", msText(ms), bytesText(bytes))
		case ms != "" && ms != "-1":
			keep = "records are deleted after " + msText(ms)
		case bytes != "" && bytes != "-1":
			keep = "records are deleted past " + bytesText(bytes) + " per partition"
		}
		parts = append(parts, "delete: "+keep)
	}
	if strings.Contains(policy, "compact") {
		text := "compact: only the latest record per key is kept once a segment is cleaned; a key's tombstone (null value) removes it"
		if dr, ok := value("delete.retention.ms"); ok && dr != "" {
			if strings.HasPrefix(dr, "-") {
				text += "; tombstones themselves are kept"
			} else {
				text += "; tombstones themselves go after " + msText(dr)
			}
		}
		parts = append(parts, text+". Offsets are not a record count")
	}
	seg := []string{}
	if b, ok := value("segment.bytes"); ok {
		seg = append(seg, bytesText(b))
	}
	if ms, ok := value("segment.ms"); ok {
		seg = append(seg, msText(ms))
	}
	if len(seg) > 0 {
		parts = append(parts, "segments roll at "+strings.Join(seg, " or ")+" (cleanup acts on closed segments only)")
	}
	if len(parts) == 0 {
		return policy
	}
	return strings.Join(parts, "\n            ")
}

func msText(ms string) string {
	n, err := strconv.ParseInt(ms, 10, 64)
	if err != nil {
		return ms
	}
	if n < 0 {
		return "never"
	}
	d := time.Duration(n) * time.Millisecond
	switch {
	case d >= 24*time.Hour && d%(24*time.Hour) == 0:
		return fmt.Sprintf("%dd", d/(24*time.Hour))
	case d >= time.Hour && d%time.Hour == 0:
		return fmt.Sprintf("%dh", d/time.Hour)
	}
	return d.String()
}

func bytesText(b string) string {
	n, err := strconv.ParseInt(b, 10, 64)
	if err != nil || n < 0 {
		return b
	}
	return sizeText(n)
}

// sizeText renders a byte count: 812 B, 3.4 KiB, 1.0 GiB.
func sizeText(n int64) string {
	const unit = 1024
	if n < unit {
		return fmt.Sprintf("%d B", n)
	}
	div, exp := int64(unit), 0
	for m := n / unit; m >= unit; m /= unit {
		div *= unit
		exp++
	}
	return fmt.Sprintf("%.1f %ciB", float64(n)/float64(div), "KMGTPE"[exp])
}

func showPartitions(ctx context.Context, c *cli, adm *kadm.Client, full string, td kadm.TopicDetail, compacted bool) error {
	starts, err := adm.ListStartOffsets(ctx, full)
	if err != nil {
		return err
	}
	ends, err := adm.ListEndOffsets(ctx, full)
	if err != nil {
		return err
	}
	parts := make([]int32, 0, len(td.Partitions))
	for p := range td.Partitions {
		parts = append(parts, p)
	}
	sort.Slice(parts, func(i, j int) bool { return parts[i] < parts[j] })
	sizes := map[int32]int64{}
	set := kadm.TopicsSet{}
	set.Add(full, parts...)
	sizeKnown := false
	if dirs, err := adm.DescribeAllLogDirs(ctx, set); err == nil {
		dirs.Each(func(d kadm.DescribedLogDir) {
			if d.Err != nil {
				return
			}
			for _, ps := range d.Topics {
				for p, dp := range ps {
					if dp.Topic == full {
						sizeKnown = true
						if dp.Size > sizes[p] {
							sizes[p] = dp.Size // one replica's size; replicas hold the same log
						}
					}
				}
			}
		})
	}
	first, last := map[int32]int64{}, map[int32]int64{}
	for _, p := range parts {
		s, _ := starts.Lookup(full, p)
		e, _ := ends.Lookup(full, p)
		if e.Offset > s.Offset {
			first[p], last[p] = s.Offset, e.Offset-1
		}
	}
	firstT := brokerTimes(ctx, map[string]map[int32]int64{full: first}, 5*time.Second)[full]
	lastT := brokerTimes(ctx, map[string]map[int32]int64{full: last}, 5*time.Second)[full]

	count := "RECORDS"
	if compacted {
		count = "OFFSETS"
	}
	c.printf("partitions (%d)\n", len(parts))
	c.printf("  %-5s %-7s %-9s %-9s %-11s %-11s %-9s %-10s %-21s %s\n", "PART", "LEADER", "REPLICAS", "ISR", "START", "END", count,
		"SIZE", "FIRST (broker)", "LAST (broker)")
	var total, totalSize int64
	for _, p := range parts {
		pd := td.Partitions[p]
		s, _ := starts.Lookup(full, p)
		e, _ := ends.Lookup(full, p)
		n := max(e.Offset-s.Offset, 0)
		total += n
		size := "?"
		if sizeKnown {
			size = sizeText(sizes[p])
			totalSize += sizes[p]
		}
		ft, lt := "-", "-"
		if t, ok := firstT[p]; ok {
			ft = t.Format(time.RFC3339)
		}
		if t, ok := lastT[p]; ok {
			lt = t.Format(time.RFC3339)
		}
		c.printf("  %-5d %-7d %-9s %-9s %-11d %-11d %-9d %-10s %-21s %s\n", p, pd.Leader, int32List(pd.Replicas), int32List(pd.ISR),
			s.Offset, e.Offset, n, size, ft, lt)
		if len(pd.ISR) < len(pd.Replicas) {
			c.printf("        partition %d is under-replicated: %d of %d replicas in sync\n", p, len(pd.ISR), len(pd.Replicas))
		}
	}
	sizeTotal := "unknown"
	if sizeKnown {
		sizeTotal = sizeText(totalSize)
	}
	c.printf("  total %d %s, %s on disk\n", total, strings.ToLower(count), sizeTotal)
	return nil
}

func int32List(xs []int32) string {
	if len(xs) == 0 {
		return "-"
	}
	parts := make([]string, len(xs))
	for i, x := range xs {
		parts[i] = strconv.Itoa(int(x))
	}
	return strings.Join(parts, ",")
}

// showTopicGroups lists the groups of this namespace with committed offsets on the topic.
func showTopicGroups(ctx context.Context, c *cli, adm *kadm.Client, full string) error {
	listed, err := adm.ListGroups(ctx)
	if err != nil {
		return err
	}
	ns := topics.Namespace()
	var names []string
	for _, g := range listed.Groups() {
		if (ns == "" && sandbox.IsNamespaced(g)) || (ns != "" && !strings.HasPrefix(g, ns+".")) {
			continue
		}
		names = append(names, g)
	}
	sort.Strings(names)
	ends, _ := adm.ListEndOffsets(ctx, full)
	desc, _ := adm.DescribeGroups(ctx, names...)
	type row struct {
		group, state string
		members      int
		lag          int64
		parts        int
	}
	var rows []row
	for _, g := range names {
		offs, err := adm.FetchOffsetsForTopics(ctx, g, full)
		if err != nil {
			continue
		}
		r := row{group: topics.Strip(g)}
		offs.Each(func(o kadm.OffsetResponse) {
			if o.Err != nil || o.At < 0 || o.Topic != full {
				return
			}
			r.parts++
			if e, ok := ends.Lookup(full, o.Partition); ok && e.Err == nil {
				r.lag += max(e.Offset-o.At, 0)
			}
		})
		if r.parts == 0 {
			continue
		}
		if d, ok := desc[g]; ok {
			r.state, r.members = d.State, len(d.Members)
		}
		rows = append(rows, r)
	}
	if len(rows) == 0 {
		c.printf("groups      none has committed offsets on it\n")
		return nil
	}
	c.printf("groups with committed offsets on it\n")
	c.printf("  %-26s %-12s %-8s %-11s %s\n", "GROUP", "STATE", "MEMBERS", "PARTITIONS", "LAG")
	for _, r := range rows {
		c.printf("  %-26s %-12s %-8d %-11d %d\n", r.group, r.state, r.members, r.parts, r.lag)
	}
	return nil
}
