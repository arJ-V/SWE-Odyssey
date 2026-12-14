// Package sandbox makes and drops sandboxes (ADR 0006): a private copy of the deployed
// environment to run a change against.
//
// Sandbox N is
//   - database sy_sbx_N, a copy of the production template (streamyard_production: the database as
//     it was before anyone's changes);
//   - every production topic copied to sbxN.<topic>, partition by partition, so offsets, keys,
//     values, headers and timestamps are the same as production's now;
//   - every production consumer group's committed offsets copied to sbxN.<group>;
//   - registry subjects registered in the sandbox go to sbxN.<subject> (deploy does it).
//
// Run anything in it with SY_NAMESPACE=sbxN and PGDATABASE=sy_sbx_N. At most two sandboxes are
// live at a time: each holds a full copy of the data in the services' memory.
package sandbox

import (
	"context"
	"fmt"
	"io"
	"os"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/registry"
)

// Template is the database sandboxes are copied from.
const Template = "streamyard_production"

// MaxLive is how many sandboxes may exist at once.
const MaxLive = 2

var (
	sbxPrefix   = regexp.MustCompile(`^sbx([0-9]+)\.`)
	namespaced  = regexp.MustCompile(`^(sbx[0-9]+|ns-[a-z0-9-]+|g[0-9a-f]{12})\.`)
	sbxDatabase = regexp.MustCompile(`^sy_sbx_([0-9]+)$`)
)

// IsNamespaced reports whether a topic or group belongs to a namespace (a sandbox or a test).
func IsNamespaced(name string) bool { return namespaced.MatchString(name) }

// Sandbox is one sandbox.
type Sandbox struct {
	Number   int
	Name     string
	Database string
}

func of(n int) Sandbox {
	return Sandbox{Number: n, Name: fmt.Sprintf("sbx%d", n), Database: fmt.Sprintf("sy_sbx_%d", n)}
}

// Env is the shell line that points a process at the sandbox.
func (s Sandbox) Env() string {
	return fmt.Sprintf("export SY_NAMESPACE=%s PGDATABASE=%s", s.Name, s.Database)
}

// Apply points this process at the sandbox.
func (s Sandbox) Apply() {
	os.Setenv("SY_NAMESPACE", s.Name)
	os.Setenv("PGDATABASE", s.Database)
}

type clients struct {
	pool *pgxpool.Pool
	cl   *kgo.Client
	adm  *kadm.Client
}

func connect(ctx context.Context) (*clients, error) {
	pool, err := pg.Open(ctx, 2)
	if err != nil {
		return nil, err
	}
	cl, err := kafkax.NewClient(kgo.RecordPartitioner(kgo.ManualPartitioner()), kgo.ProducerLinger(0),
		kgo.MaxBufferedRecords(200000), kgo.ProducerBatchMaxBytes(1000000), kgo.RequiredAcks(kgo.AllISRAcks()))
	if err != nil {
		pool.Close()
		return nil, err
	}
	return &clients{pool: pool, cl: cl, adm: kadm.NewClient(cl)}, nil
}

func (c *clients) close() {
	c.cl.Close()
	c.pool.Close()
}

// List returns the live sandboxes.
func List(ctx context.Context) ([]Sandbox, error) {
	c, err := connect(ctx)
	if err != nil {
		return nil, err
	}
	defer c.close()
	return c.list(ctx)
}

func (c *clients) list(ctx context.Context) ([]Sandbox, error) {
	seen := map[int]bool{}
	rows, err := c.pool.Query(ctx, `SELECT datname FROM pg_database`)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			rows.Close()
			return nil, err
		}
		if m := sbxDatabase.FindStringSubmatch(name); m != nil {
			n, _ := strconv.Atoi(m[1])
			seen[n] = true
		}
	}
	rows.Close()
	topics, err := c.adm.ListTopics(ctx)
	if err != nil {
		return nil, err
	}
	for name := range topics {
		if m := sbxPrefix.FindStringSubmatch(name); m != nil {
			n, _ := strconv.Atoi(m[1])
			seen[n] = true
		}
	}
	var out []Sandbox
	for n := range seen {
		out = append(out, of(n))
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Number < out[j].Number })
	return out, nil
}

// Create makes the next free sandbox.
func Create(ctx context.Context, root string, out io.Writer) (Sandbox, error) {
	c, err := connect(ctx)
	if err != nil {
		return Sandbox{}, err
	}
	defer c.close()
	live, err := c.list(ctx)
	if err != nil {
		return Sandbox{}, err
	}
	if len(live) >= MaxLive {
		var names []string
		for _, s := range live {
			names = append(names, s.Name)
		}
		return Sandbox{}, fmt.Errorf("sandbox: %d sandboxes are live (%s); drop one first (streamctl sandbox drop N)", len(live), strings.Join(names, ", "))
	}
	taken := map[int]bool{}
	for _, s := range live {
		taken[s.Number] = true
	}
	n := 1
	for taken[n] {
		n++
	}
	sb := of(n)
	t0 := time.Now()
	if _, err := c.pool.Exec(ctx, fmt.Sprintf(`CREATE DATABASE %s TEMPLATE %s STRATEGY FILE_COPY`, sb.Database, Template)); err != nil {
		return Sandbox{}, fmt.Errorf("sandbox: database: %w", err)
	}
	fmt.Fprintf(out, "sandbox %s: database %s copied from %s (%.1fs)\n", sb.Name, sb.Database, Template, time.Since(t0).Seconds())
	if err := c.copyTopics(ctx, sb, out); err != nil {
		return sb, err
	}
	if err := c.copyGroups(ctx, sb, out); err != nil {
		return sb, err
	}
	fmt.Fprintf(out, "sandbox %s ready in %.1fs. Use it with:\n  %s\n", sb.Name, time.Since(t0).Seconds(), sb.Env())
	return sb, nil
}

func (c *clients) copyTopics(ctx context.Context, sb Sandbox, out io.Writer) error {
	t0 := time.Now()
	live, err := c.adm.ListTopics(ctx)
	if err != nil {
		return err
	}
	var names []string
	for name, d := range live {
		if d.IsInternal || IsNamespaced(name) || strings.HasPrefix(name, "_") {
			continue
		}
		names = append(names, name)
	}
	sort.Strings(names)
	if len(names) == 0 {
		return nil
	}
	cfgs, err := c.adm.DescribeTopicConfigs(ctx, names...)
	if err != nil {
		return err
	}
	for _, rc := range cfgs {
		set := map[string]*string{}
		for _, kv := range rc.Configs {
			if kv.Source == kmsgDynamicTopic {
				set[kv.Key] = kv.Value
			}
		}
		resp, err := c.adm.CreateTopic(ctx, int32(len(live[rc.Name].Partitions)), 1, set, sb.Name+"."+rc.Name)
		if err == nil {
			err = resp.Err
		}
		if err != nil {
			return fmt.Errorf("sandbox: creating %s.%s: %w", sb.Name, rc.Name, err)
		}
	}
	ends, err := kafkax.EndOffsets(ctx, c.adm, names...)
	if err != nil {
		return err
	}
	assign := map[string]map[int32]kgo.Offset{}
	left := 0
	for t, parts := range ends {
		for p, end := range parts {
			if end == 0 {
				continue
			}
			if assign[t] == nil {
				assign[t] = map[int32]kgo.Offset{}
			}
			assign[t][p] = kgo.NewOffset().AtStart()
			left++
		}
	}
	var copied int64
	if left > 0 {
		rd, err := kafkax.NewClient(kgo.ConsumePartitions(assign), kgo.FetchMaxBytes(64<<20), kgo.FetchMaxPartitionBytes(16<<20))
		if err != nil {
			return err
		}
		defer rd.Close()
		var wg sync.WaitGroup
		var mu sync.Mutex
		var perr error
		cctx, cancel := context.WithTimeout(ctx, 5*time.Minute)
		defer cancel()
		for left > 0 {
			fs := rd.PollFetches(cctx)
			if cctx.Err() != nil {
				return fmt.Errorf("sandbox: copying topics: %w", cctx.Err())
			}
			fs.EachRecord(func(r *kgo.Record) {
				end := ends[r.Topic][r.Partition]
				if r.Offset >= end {
					return
				}
				rec := &kgo.Record{Topic: sb.Name + "." + r.Topic, Partition: r.Partition, Key: r.Key, Value: r.Value,
					Timestamp: r.Timestamp, Headers: r.Headers}
				wg.Add(1)
				c.cl.Produce(cctx, rec, func(_ *kgo.Record, err error) {
					if err != nil {
						mu.Lock()
						perr = err
						mu.Unlock()
					}
					wg.Done()
				})
				copied++
				if r.Offset == end-1 {
					left--
				}
			})
		}
		wg.Wait()
		if perr != nil {
			return fmt.Errorf("sandbox: copying topics: %w", perr)
		}
	}
	fmt.Fprintf(out, "sandbox %s: %d topics, %d records copied (%.1fs)\n", sb.Name, len(names), copied, time.Since(t0).Seconds())
	return nil
}

func (c *clients) copyGroups(ctx context.Context, sb Sandbox, out io.Writer) error {
	groups, err := c.adm.ListGroups(ctx)
	if err != nil {
		return err
	}
	n := 0
	for _, g := range groups.Groups() {
		if IsNamespaced(g) {
			continue
		}
		got, err := c.adm.FetchOffsets(ctx, g)
		if err != nil {
			return err
		}
		offs := kadm.Offsets{}
		got.Each(func(o kadm.OffsetResponse) {
			if o.Err == nil && o.At >= 0 && !IsNamespaced(o.Topic) {
				offs.Add(kadm.Offset{Topic: sb.Name + "." + o.Topic, Partition: o.Partition, At: o.At, LeaderEpoch: -1, Metadata: o.Metadata})
			}
		})
		if len(offs) == 0 {
			continue
		}
		resp, err := c.adm.CommitOffsets(ctx, sb.Name+"."+g, offs)
		if err == nil {
			err = resp.Error()
		}
		if err != nil {
			return fmt.Errorf("sandbox: copying group %s: %w", g, err)
		}
		n++
	}
	fmt.Fprintf(out, "sandbox %s: %d consumer groups' offsets copied\n", sb.Name, n)
	return nil
}

// Drop removes sandbox n: its database, topics, groups and subjects.
func Drop(ctx context.Context, n int, out io.Writer) error {
	c, err := connect(ctx)
	if err != nil {
		return err
	}
	defer c.close()
	sb := of(n)
	if _, err := c.pool.Exec(ctx, fmt.Sprintf(`DROP DATABASE IF EXISTS %s WITH (FORCE)`, sb.Database)); err != nil {
		return fmt.Errorf("sandbox: dropping %s: %w", sb.Database, err)
	}
	live, err := c.adm.ListTopics(ctx)
	if err != nil {
		return err
	}
	var del []string
	for name := range live {
		if strings.HasPrefix(name, sb.Name+".") {
			del = append(del, name)
		}
	}
	if len(del) > 0 {
		if _, err := c.adm.DeleteTopics(ctx, del...); err != nil {
			return err
		}
	}
	groups, err := c.adm.ListGroups(ctx)
	if err != nil {
		return err
	}
	var gs []string
	for _, g := range groups.Groups() {
		if strings.HasPrefix(g, sb.Name+".") {
			gs = append(gs, g)
		}
	}
	if len(gs) > 0 {
		if _, err := c.adm.DeleteGroups(ctx, gs...); err != nil {
			return err
		}
	}
	reg, err := registry.FromEnv()
	if err == nil {
		if subjects, err := reg.Subjects(ctx); err == nil {
			for _, s := range subjects {
				if strings.HasPrefix(s, sb.Name+".") {
					_ = reg.DeleteSubject(ctx, s)
				}
			}
		}
	}
	fmt.Fprintf(out, "sandbox %s dropped (%d topics, %d groups)\n", sb.Name, len(del), len(gs))
	return nil
}

// kmsgDynamicTopic is the config source of a topic's own setting (kmsg.ConfigSource 1).
const kmsgDynamicTopic = 1
