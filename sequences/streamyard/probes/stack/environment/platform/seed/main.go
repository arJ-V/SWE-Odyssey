// syp: the streamyard probe tool (docs/design/streamyard/PROBES-P.md).
//
//	syp gen <bundle> <manifest>          write the synthetic production bundle (image build)
//	syp apply <bundle> <manifest>        seed an empty Redpanda from it and verify (start.sh)
//	syp digest                           hwm, group offsets, registry and a sha256 of every seeded record
//	syp sandbox <n> <manifest>           copy every production topic and group to sbx<n>.* (P16)
//	syp probe <p4|p5|p7|p8|p10|p12|p13>  the library and broker facts
//
// Connection from the environment: KAFKA_BROKERS, KAFKA_USER, KAFKA_PASSWORD, SR_URL, SR_USER,
// SR_PASSWORD (or KAFKA_PASSWORD_FILE).
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
	"github.com/twmb/franz-go/pkg/sasl/scram"
)

func env(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}

func password() string {
	if f := os.Getenv("KAFKA_PASSWORD_FILE"); f != "" {
		b, _ := os.ReadFile(f)
		return strings.TrimSpace(string(b))
	}
	return os.Getenv("KAFKA_PASSWORD")
}

func opts(extra ...kgo.Opt) []kgo.Opt {
	o := []kgo.Opt{kgo.SeedBrokers(strings.Split(env("KAFKA_BROKERS", "127.0.0.1:9092"), ",")...)}
	if u := os.Getenv("KAFKA_USER"); u != "" {
		o = append(o, kgo.SASL(scram.Auth{User: u, Pass: password()}.AsSha256Mechanism()))
	}
	return append(o, extra...)
}

func client(extra ...kgo.Opt) *kgo.Client {
	cl, err := kgo.NewClient(opts(extra...)...)
	must(err)
	return cl
}

func must(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "syp:", err)
		os.Exit(1)
	}
}

func logf(format string, a ...any) {
	fmt.Fprintf(os.Stderr, "[syp %s] %s\n", time.Now().Format("15:04:05.000"), fmt.Sprintf(format, a...))
}

// ---- schema registry over HTTP --------------------------------------------------------------

func sr(method, path string, body any) (int, []byte) {
	var rd io.Reader
	if body != nil {
		b, _ := json.Marshal(body)
		rd = bytes.NewReader(b)
	}
	req, _ := http.NewRequest(method, env("SR_URL", "http://127.0.0.1:8081")+path, rd)
	req.Header.Set("Content-Type", "application/vnd.schemaregistry.v1+json")
	if u := env("SR_USER", os.Getenv("KAFKA_USER")); u != "" {
		pw := os.Getenv("SR_PASSWORD")
		if pw == "" {
			pw = password()
		}
		req.SetBasicAuth(u, pw)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return 0, []byte(err.Error())
	}
	defer resp.Body.Close()
	out, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, out
}

// ---- apply ----------------------------------------------------------------------------------

func apply(bundlePath, manifestPath string) {
	t0 := time.Now()
	b, err := readBundle(bundlePath)
	must(err)
	var m Manifest
	mb, err := os.ReadFile(manifestPath)
	must(err)
	must(json.Unmarshal(mb, &m))
	tRead := time.Since(t0)

	cl := client(kgo.RecordPartitioner(kgo.ManualPartitioner()), kgo.ProducerLinger(0),
		kgo.MaxBufferedRecords(100000), kgo.ProducerBatchMaxBytes(1000000), kgo.ProducerBatchCompression(kgo.NoCompression()))
	defer cl.Close()
	adm := kadm.NewClient(cl)
	ctx := context.Background()

	// wait for the Kafka API with SASL
	for i := 0; ; i++ {
		if _, err := adm.ListBrokers(ctx); err == nil {
			break
		} else if i > 120 {
			must(fmt.Errorf("kafka api not ready: %w", err))
		}
		time.Sleep(250 * time.Millisecond)
	}
	t1 := time.Now()
	for _, t := range b.Topics {
		cfg := map[string]*string{}
		for k, v := range t.Configs {
			cfg[k] = &v
		}
		r, err := adm.CreateTopic(ctx, t.Partitions, 1, cfg, t.Name)
		must(err)
		must(r.Err)
	}
	tTopics := time.Since(t1)

	t2 := time.Now()
	for i := 0; ; i++ { // registry up
		if code, _ := sr("GET", "/subjects", nil); code == 200 {
			break
		} else if i > 120 {
			must(fmt.Errorf("schema registry not ready (%d)", code))
		}
		time.Sleep(250 * time.Millisecond)
	}
	for _, op := range b.Registry {
		switch op.Op {
		case "register":
			code, out := sr("POST", "/subjects/"+op.Subject+"/versions", map[string]string{"schema": op.Schema})
			var r struct{ ID int }
			json.Unmarshal(out, &r)
			if code != 200 || r.ID != op.ID {
				must(fmt.Errorf("register %s: want id %d, got %d %s", op.Subject, op.ID, code, out))
			}
		case "config":
			if code, out := sr("PUT", "/config/"+op.Subject, map[string]string{"compatibility": op.Compat}); code != 200 {
				must(fmt.Errorf("config %s: %d %s", op.Subject, code, out))
			}
		case "softdelete":
			if code, out := sr("DELETE", fmt.Sprintf("/subjects/%s/versions/%d", op.Subject, op.Version), nil); code != 200 {
				must(fmt.Errorf("soft delete %s/%d: %d %s", op.Subject, op.Version, code, out))
			}
		}
	}
	tReg := time.Since(t2)

	t3 := time.Now()
	var wg sync.WaitGroup
	errs := make(chan error, len(b.Parts))
	sem := make(chan struct{}, 8)
	for _, pd := range b.Parts {
		wg.Add(1)
		go func(pd PartData) {
			defer wg.Done()
			sem <- struct{}{}
			defer func() { <-sem }()
			for i := 0; i < len(pd.Recs); i += 5000 {
				j := min(i+5000, len(pd.Recs))
				batch := make([]*kgo.Record, 0, j-i)
				for _, r := range pd.Recs[i:j] {
					rec := &kgo.Record{Topic: pd.Hdr.Topic, Partition: pd.Hdr.Part, Key: r.Key, Value: r.Value,
						Timestamp: time.UnixMilli(r.TS)}
					for _, h := range r.Headers {
						rec.Headers = append(rec.Headers, kgo.RecordHeader{Key: h.K, Value: []byte(h.V)})
					}
					batch = append(batch, rec)
				}
				if err := cl.ProduceSync(ctx, batch...).FirstErr(); err != nil {
					errs <- fmt.Errorf("%s/%d: %w", pd.Hdr.Topic, pd.Hdr.Part, err)
					return
				}
			}
		}(pd)
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		must(err)
	}
	tRecs := time.Since(t3)

	t4 := time.Now()
	byGroup := map[string]kadm.Offsets{}
	for _, g := range b.Groups {
		offs := byGroup[g.Group]
		if offs == nil {
			offs = kadm.Offsets{}
			byGroup[g.Group] = offs
		}
		offs.Add(kadm.Offset{Topic: g.Topic, Partition: g.Part, At: g.Offset, LeaderEpoch: -1, Metadata: g.Metadata})
	}
	for group, offs := range byGroup {
		r, err := adm.CommitOffsets(ctx, group, offs)
		must(err)
		must(r.Error())
	}
	tGroups := time.Since(t4)

	t5 := time.Now()
	must(verify(adm, &m))
	sum := sampleDigest(&m, []string{"orders.v2:0", "inventory.state:3", "payments.v1:5"})
	tVerify := time.Since(t5)
	logf("seeded %d records (%d MB) in %.1fs: read %.1fs topics %.1fs registry %.1fs records %.1fs groups %.1fs verify %.1fs sample %s",
		m.Records, m.Bytes>>20, time.Since(t0).Seconds(), tRead.Seconds(), tTopics.Seconds(), tReg.Seconds(), tRecs.Seconds(),
		tGroups.Seconds(), tVerify.Seconds(), sum[:16])
}

func verify(adm *kadm.Client, m *Manifest) error {
	ctx := context.Background()
	topics := make([]string, 0, len(m.Topics))
	for t := range m.Topics {
		topics = append(topics, t)
	}
	ends, err := adm.ListEndOffsets(ctx, topics...)
	if err != nil {
		return err
	}
	for t, hwm := range m.Topics {
		for p, want := range hwm {
			o, ok := ends.Lookup(t, int32(p))
			if !ok || o.Err != nil || o.Offset != want {
				return fmt.Errorf("hwm %s/%d: want %d, got %+v", t, p, want, o)
			}
		}
	}
	for g, byTopic := range m.Groups {
		got, err := adm.FetchOffsets(ctx, g)
		if err != nil {
			return err
		}
		for t, offs := range byTopic {
			for p, want := range offs {
				o, ok := got.Lookup(t, int32(p))
				if !ok || o.At != want {
					return fmt.Errorf("group %s %s/%d: want %d, got %+v", g, t, p, want, o)
				}
			}
		}
	}
	for s, ids := range m.Subjects {
		code, out := sr("GET", "/subjects/"+s+"/versions", nil)
		var vs []int
		json.Unmarshal(out, &vs)
		if code != 200 || len(vs) != len(ids) {
			return fmt.Errorf("subject %s: want %d live versions, got %d %s", s, len(ids), code, out)
		}
	}
	return nil
}

// consume partitions from the start to their manifest hwm; hash (partition, offset, key, value, headers, ts)
func hashPartitions(m *Manifest, parts []string, prefix string) map[string]string {
	assign := map[string]map[int32]kgo.Offset{}
	want := map[string]int64{}
	for _, tp := range parts {
		var t string
		var p int32
		i := strings.LastIndexByte(tp, ':')
		t = tp[:i]
		fmt.Sscan(tp[i+1:], &p)
		hwm := m.Topics[t][p]
		if hwm == 0 {
			continue
		}
		if assign[prefix+t] == nil {
			assign[prefix+t] = map[int32]kgo.Offset{}
		}
		assign[prefix+t][p] = kgo.NewOffset().AtStart()
		want[fmt.Sprintf("%s:%d", t, p)] = hwm
	}
	cl := client(kgo.ConsumePartitions(assign), kgo.FetchMaxBytes(64<<20), kgo.FetchMaxPartitionBytes(16<<20))
	defer cl.Close()
	hs := map[string]interface{ Write([]byte) (int, error); Sum([]byte) []byte }{}
	for k := range want {
		hs[k] = sha256.New()
	}
	left := len(want)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()
	for left > 0 {
		fs := cl.PollFetches(ctx)
		if ctx.Err() != nil {
			must(fmt.Errorf("timeout hashing, %d partitions left", left))
		}
		fs.EachRecord(func(r *kgo.Record) {
			k := fmt.Sprintf("%s:%d", strings.TrimPrefix(r.Topic, prefix), r.Partition)
			if r.Offset >= want[k] {
				return
			}
			h := hs[k]
			fmt.Fprintf(h, "%d|%d|%d|", r.Partition, r.Offset, r.Timestamp.UnixMilli())
			h.Write(r.Key)
			h.Write([]byte{0})
			h.Write(r.Value)
			for _, x := range r.Headers {
				fmt.Fprintf(h, "|%s=%s", x.Key, x.Value)
			}
			h.Write([]byte{'\n'})
			if r.Offset == want[k]-1 {
				left--
			}
		})
	}
	out := map[string]string{}
	for k, h := range hs {
		out[k] = hex.EncodeToString(h.Sum(nil))
	}
	return out
}

func sampleDigest(m *Manifest, parts []string) string {
	hs := hashPartitions(m, parts, "")
	keys := make([]string, 0, len(hs))
	for k := range hs {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	all := sha256.New()
	for _, k := range keys {
		fmt.Fprintf(all, "%s=%s\n", k, hs[k])
	}
	return hex.EncodeToString(all.Sum(nil))
}

func allParts(m *Manifest) []string {
	var parts []string
	for t, hwm := range m.Topics {
		for p := range hwm {
			parts = append(parts, fmt.Sprintf("%s:%d", t, p))
		}
	}
	sort.Strings(parts)
	return parts
}

// digest: everything P3 compares between two resets.
func digest(manifestPath, prefix string) {
	var m Manifest
	mb, err := os.ReadFile(manifestPath)
	must(err)
	must(json.Unmarshal(mb, &m))
	t0 := time.Now()
	cl := client()
	defer cl.Close()
	adm := kadm.NewClient(cl)
	ctx := context.Background()
	out := map[string]any{}
	topics := []string{}
	for t := range m.Topics {
		topics = append(topics, prefix+t)
	}
	ends, err := adm.ListEndOffsets(ctx, topics...)
	must(err)
	hw := map[string]int64{}
	ends.Each(func(o kadm.ListedOffset) { hw[fmt.Sprintf("%s:%d", o.Topic, o.Partition)] = o.Offset })
	out["hwm"] = hw
	groups := map[string]map[string]int64{}
	for g := range m.Groups {
		got, err := adm.FetchOffsets(ctx, prefix+g)
		must(err)
		gm := map[string]int64{}
		got.Each(func(o kadm.OffsetResponse) { gm[fmt.Sprintf("%s:%d", o.Topic, o.Partition)] = o.At })
		groups[g] = gm
	}
	out["groups"] = groups
	if prefix == "" {
		reg := map[string]any{}
		for s := range m.Subjects {
			_, vs := sr("GET", "/subjects/"+s+"/versions", nil)
			var versions []int
			json.Unmarshal(vs, &versions)
			ids := []int{}
			for _, v := range versions {
				_, o := sr("GET", fmt.Sprintf("/subjects/%s/versions/%d", s, v), nil)
				var r struct{ ID int }
				json.Unmarshal(o, &r)
				ids = append(ids, r.ID)
			}
			_, c := sr("GET", "/config/"+s, nil)
			reg[s] = map[string]any{"versions": versions, "ids": ids, "config": strings.TrimSpace(string(c))}
		}
		out["registry"] = reg
	}
	parts := hashPartitions(&m, allParts(&m), prefix)
	out["records"] = parts
	all := sha256.New()
	keys := make([]string, 0, len(parts))
	for k := range parts {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		fmt.Fprintf(all, "%s=%s\n", k, parts[k])
	}
	out["records_sha256"] = hex.EncodeToString(all.Sum(nil))
	out["seconds"] = time.Since(t0).Seconds()
	j, _ := json.MarshalIndent(out, "", " ")
	fmt.Println(string(j))
}

// sandbox: copy every production topic (same partitions and configs, offsets identical) and every
// group's committed offsets to sbx<n>.* (P16).
func sandbox(n, manifestPath string) {
	var m Manifest
	mb, err := os.ReadFile(manifestPath)
	must(err)
	must(json.Unmarshal(mb, &m))
	t0 := time.Now()
	prefix := "sbx" + n + "."
	cl := client(kgo.RecordPartitioner(kgo.ManualPartitioner()), kgo.ProducerLinger(0), kgo.MaxBufferedRecords(200000),
		kgo.ProducerBatchMaxBytes(1000000))
	defer cl.Close()
	adm := kadm.NewClient(cl)
	ctx := context.Background()
	topics := []string{}
	for t := range m.Topics {
		topics = append(topics, t)
	}
	cfgs, err := adm.DescribeTopicConfigs(ctx, topics...)
	must(err)
	for _, rc := range cfgs {
		c := map[string]*string{}
		for _, kv := range rc.Configs {
			if kv.Source == 1 /* DYNAMIC_TOPIC_CONFIG */ {
				c[kv.Key] = kv.Value
			}
		}
		r, err := adm.CreateTopic(ctx, int32(len(m.Topics[rc.Name])), 1, c, prefix+rc.Name)
		must(err)
		must(r.Err)
	}
	tCreate := time.Since(t0)
	// consume every partition from the start, produce each record to the same partition of the copy
	assign := map[string]map[int32]kgo.Offset{}
	left := 0
	for t, hwm := range m.Topics {
		for p, h := range hwm {
			if h == 0 {
				continue
			}
			if assign[t] == nil {
				assign[t] = map[int32]kgo.Offset{}
			}
			assign[t][int32(p)] = kgo.NewOffset().AtStart()
			left++
		}
	}
	rd := client(kgo.ConsumePartitions(assign), kgo.FetchMaxBytes(64<<20), kgo.FetchMaxPartitionBytes(16<<20))
	defer rd.Close()
	var copied int64
	var inflight sync.WaitGroup
	var perr error
	var mu sync.Mutex
	for left > 0 {
		fs := rd.PollFetches(ctx)
		fs.EachRecord(func(r *kgo.Record) {
			if r.Offset >= m.Topics[r.Topic][r.Partition] {
				return
			}
			rec := &kgo.Record{Topic: prefix + r.Topic, Partition: r.Partition, Key: r.Key, Value: r.Value,
				Timestamp: r.Timestamp, Headers: r.Headers}
			inflight.Add(1)
			cl.Produce(ctx, rec, func(_ *kgo.Record, err error) {
				if err != nil {
					mu.Lock()
					perr = err
					mu.Unlock()
				}
				inflight.Done()
			})
			copied++
			if r.Offset == m.Topics[r.Topic][r.Partition]-1 {
				left--
			}
		})
	}
	inflight.Wait()
	must(perr)
	tCopy := time.Since(t0) - tCreate
	for g, byTopic := range m.Groups {
		got, err := adm.FetchOffsets(ctx, g)
		must(err)
		offs := kadm.Offsets{}
		for t := range byTopic {
			got.Each(func(o kadm.OffsetResponse) {
				if o.Topic == t {
					offs.Add(kadm.Offset{Topic: prefix + t, Partition: o.Partition, At: o.At, LeaderEpoch: -1, Metadata: o.Metadata})
				}
			})
		}
		r, err := adm.CommitOffsets(ctx, prefix+g, offs)
		must(err)
		must(r.Error())
	}
	logf("sandbox %s: %d topics, %d records copied, groups copied, in %.1fs (create %.1fs, copy %.1fs)", prefix,
		len(topics), copied, time.Since(t0).Seconds(), tCreate.Seconds(), tCopy.Seconds())
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: syp gen|apply|digest|sandbox|probe ...")
		os.Exit(2)
	}
	switch os.Args[1] {
	case "gen":
		must(generate(os.Args[2], os.Args[3]))
	case "apply":
		apply(os.Args[2], os.Args[3])
	case "digest":
		prefix := ""
		if len(os.Args) > 3 {
			prefix = os.Args[3]
		}
		digest(os.Args[2], prefix)
	case "sandbox":
		sandbox(os.Args[2], os.Args[3])
	case "probe":
		probe(os.Args[2], os.Args[3:])
	default:
		fmt.Fprintln(os.Stderr, "unknown command", os.Args[1])
		os.Exit(2)
	}
}
