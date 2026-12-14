package streamctl

// `streamctl dlq stats`: counts of a group's dead letters (ADR 0003) instead of the letters
// themselves: by reason, by origin partition, by consumer, by day or by error, with the first and
// last dead_at, the envelope versions, and how many of them sy-audit has indexed in dead_letters;
// --by range gives the runs of consecutive origin offsets the letters cover (what a redrive or a
// replay of them would have to cover). Counting is pkg/dlq's Summary. It reads the dead-letter
// topics as inspect-dlq does; it never writes to them.

import (
	"context"
	"fmt"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

func init() {
	extend("dlq", "stats", "stats [GROUP...] [--by reason|origin|consumer|day|error|range]", runDLQStats)
}

// letterKeys are the ways letters can be counted.
var letterKeys = map[string]func(l dlq.Letter) string{
	"reason":   func(l dlq.Letter) string { return orDash(l.Reason) },
	"origin":   func(l dlq.Letter) string { return fmt.Sprintf("%s/%d", orDash(l.OriginTopic), l.OriginPartition) },
	"consumer": func(l dlq.Letter) string { return orDash(l.Consumer) },
	"day": func(l dlq.Letter) string {
		if l.DeadAt.IsZero() {
			return "-"
		}
		return l.DeadAt.UTC().Format(time.DateOnly)
	},
	"error": func(l dlq.Letter) string { return errorShape(l.Error) },
}

var (
	particular = regexp.MustCompile(`[\w-]*[0-9][\w-]*`)
	quotedArg  = regexp.MustCompile(`"[^"]*"`)
)

// errorShape is an error message with its particulars taken out, so letters that failed the same
// way count together: words with a digit in them (ids, numbers, times) become N, quoted values
// "…", and it is cut at 90 characters.
func errorShape(msg string) string {
	if msg == "" {
		return "-"
	}
	s := quotedArg.ReplaceAllString(msg, `"…"`)
	s = particular.ReplaceAllString(s, "N")
	if r := []rune(s); len(r) > 90 {
		s = string(r[:90]) + "…"
	}
	return s
}

// letterStats is the count of one value of a key.
type letterStats struct {
	value       string
	n           int
	first, last time.Time
}

func runDLQStats(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("dlq stats")
	by := fs.String("by", "", "count by reason, origin, consumer, day or error, or list the origin ranges (default: a summary of each)")
	named, err := parse(fs, args)
	if err != nil {
		return err
	}
	if *by != "" && *by != "range" && letterKeys[*by] == nil {
		return usage("--by takes reason, origin, consumer, day, error or range")
	}
	groups := named
	if len(groups) == 0 {
		reg, err := dlq.LoadRegistry(c.repo())
		if err != nil {
			return err
		}
		for _, e := range reg.Topics {
			groups = append(groups, e.Group)
		}
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	exists := map[string]bool{}
	if live, err := adm.ListTopics(ctx); err == nil {
		for _, n := range live.Names() {
			exists[n] = true
		}
	}
	cl.Close()
	pool := openPoolQuietly(ctx)
	if pool != nil {
		defer pool.Close()
	}
	for i, g := range groups {
		if i > 0 {
			c.printf("\n")
		}
		topic := topics.DLQ(g)
		if !exists[topic] {
			c.printf("%s: no such topic\n", topics.Strip(topic))
			continue
		}
		recs, err := readLetters(ctx, g)
		if err != nil {
			return fmt.Errorf("dlq stats: %s: %w", g, err)
		}
		var letters []dlq.Letter
		unreadable := 0
		for _, r := range recs {
			l, err := dlq.Parse(r)
			if err != nil {
				unreadable++
				continue
			}
			letters = append(letters, l)
		}
		printLetterSummary(c, topics.Strip(topic), letters, unreadable)
		if pool != nil {
			printIndexed(ctx, c, pool, topics.Strip(topic), len(recs))
		}
		switch {
		case *by == "range":
			for _, r := range dlq.OriginRanges(letters) {
				c.printf("  %s\n", r)
			}
		case *by != "":
			printLetterTable(c, *by, countLetters(letters, letterKeys[*by]))
		case len(letters) > 0:
			for _, k := range []string{"reason", "origin", "consumer"} {
				c.printf("  %-9s %s\n", k, inlineCounts(countLetters(letters, letterKeys[k])))
			}
		}
	}
	return nil
}

func printLetterSummary(c *cli, topic string, letters []dlq.Letter, unreadable int) {
	if len(letters) == 0 && unreadable == 0 {
		c.printf("%s: no letters\n", topic)
		return
	}
	sum := dlq.Summarize(letters)
	first, last := sum.First, sum.Last
	var envs []string
	for _, v := range []int{2, 1} {
		if sum.ByEnvelope[v] > 0 {
			envs = append(envs, fmt.Sprintf("envelope v%d %d", v, sum.ByEnvelope[v]))
		}
	}
	line := fmt.Sprintf("%s: %d letter(s)", topic, len(letters)+unreadable)
	if len(envs) > 0 {
		line += " (" + strings.Join(envs, ", ") + ")"
	}
	if !first.IsZero() {
		line += fmt.Sprintf(", dead from %s to %s", first.UTC().Format(time.RFC3339), last.UTC().Format(time.RFC3339))
	}
	c.printf("%s\n", line)
	if unreadable > 0 {
		c.printf("  %d record(s) without envelope headers (not letters; inspect-dlq shows them)\n", unreadable)
	}
}

// printIndexed compares the topic with sy-audit's index of it.
func printIndexed(ctx context.Context, c *cli, pool *pgxpool.Pool, topic string, onTopic int) {
	var n int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM dead_letters WHERE dlq_topic = $1`, topic).Scan(&n); err != nil {
		return
	}
	note := ""
	switch {
	case n < onTopic:
		note = " (sy-audit has not indexed the rest: is it running?)"
	case n > onTopic:
		note = " (the index holds letters the topic no longer has: deleted or past retention)"
	}
	c.printf("  indexed   %d of %d in dead_letters%s\n", n, onTopic, note)
}

func countLetters(letters []dlq.Letter, key func(dlq.Letter) string) []letterStats {
	byValue := map[string]*letterStats{}
	for _, l := range letters {
		v := key(l)
		s := byValue[v]
		if s == nil {
			s = &letterStats{value: v}
			byValue[v] = s
		}
		s.n++
		if !l.DeadAt.IsZero() {
			if s.first.IsZero() || l.DeadAt.Before(s.first) {
				s.first = l.DeadAt
			}
			if l.DeadAt.After(s.last) {
				s.last = l.DeadAt
			}
		}
	}
	out := make([]letterStats, 0, len(byValue))
	for _, s := range byValue {
		out = append(out, *s)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].n != out[j].n {
			return out[i].n > out[j].n
		}
		return out[i].value < out[j].value
	})
	return out
}

func inlineCounts(stats []letterStats) string {
	parts := make([]string, 0, len(stats))
	for _, s := range stats {
		parts = append(parts, fmt.Sprintf("%s %d", s.value, s.n))
	}
	return strings.Join(parts, ", ")
}

func printLetterTable(c *cli, by string, stats []letterStats) {
	if len(stats) == 0 {
		return
	}
	width := len(by)
	for _, s := range stats {
		width = max(width, len([]rune(s.value)))
	}
	width = min(width, 92)
	c.printf("  %-*s %-7s %-21s %s\n", width, strings.ToUpper(by), "LETTERS", "FIRST DEAD", "LAST DEAD")
	for _, s := range stats {
		first, last := "-", "-"
		if !s.first.IsZero() {
			first, last = s.first.UTC().Format(time.RFC3339), s.last.UTC().Format(time.RFC3339)
		}
		c.printf("  %-*s %-7d %-21s %s\n", width, s.value, s.n, first, last)
	}
}
