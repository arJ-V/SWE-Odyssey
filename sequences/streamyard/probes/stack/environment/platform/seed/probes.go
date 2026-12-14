package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/hamba/avro/v2"
	"github.com/jackc/pgx/v5"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kerr"
	"github.com/twmb/franz-go/pkg/kgo"
	"github.com/twmb/franz-go/pkg/kmsg"
	"github.com/twmb/franz-go/pkg/sasl/scram"
)

var results = map[string]any{}

func record(k string, v any) {
	results[k] = v
	fmt.Fprintf(os.Stderr, "  %s: %v\n", k, v)
}

func uniq(p string) string { return fmt.Sprintf("%s-%d", p, time.Now().UnixNano()%1e9) }

func probe(which string, args []string) {
	ctx := context.Background()
	switch which {
	case "p4":
		p4(ctx)
	case "p5":
		p5(ctx)
	case "p7":
		p7()
	case "p8":
		p8()
	case "p10":
		p10(ctx)
	case "p12":
		p12(ctx, args)
	case "p13":
		p13(ctx)
	default:
		must(fmt.Errorf("unknown probe %s", which))
	}
	j, _ := json.MarshalIndent(results, "", " ")
	fmt.Println(string(j))
}

// P4: old CreateTimes accepted and kept; ListOffsets by time returns the first offset at or after.
func p4(ctx context.Context) {
	cl := client()
	defer cl.Close()
	adm := kadm.NewClient(cl)
	at := time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC).UnixMilli()
	lo, err := adm.ListOffsetsAfterMilli(ctx, at, "orders.v2")
	must(err)
	o, _ := lo.Lookup("orders.v2", 0)
	// read offsets o-1 and o of partition 0
	rd := client(kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{"orders.v2": {0: kgo.NewOffset().At(o.Offset - 1)}}))
	defer rd.Close()
	var got []*kgo.Record
	for len(got) < 2 {
		rd.PollFetches(ctx).EachRecord(func(r *kgo.Record) { got = append(got, r) })
	}
	record("p4_list_offsets_after_2026-11-01_partition0", o.Offset)
	record("p4_prev_ts", got[0].Timestamp.UTC().Format(time.RFC3339Nano))
	record("p4_at_ts", got[1].Timestamp.UTC().Format(time.RFC3339Nano))
	record("p4_first_at_or_after", got[0].Timestamp.UnixMilli() < at && got[1].Timestamp.UnixMilli() >= at)
	record("p4_timestamp_type", got[1].Attrs.TimestampType())
	// a fresh topic with retention off, a record dated 2026-10-05 produced now
	topic := uniq("p4-fresh")
	ret := "-1"
	r, err := adm.CreateTopic(ctx, 1, 1, map[string]*string{"retention.ms": &ret}, topic)
	must(err)
	must(r.Err)
	old := time.Date(2026, 10, 5, 12, 0, 0, 0, time.UTC)
	must(cl.ProduceSync(ctx, &kgo.Record{Topic: topic, Value: []byte("x"), Timestamp: old}).FirstErr())
	rd2 := client(kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: {0: kgo.NewOffset().AtStart()}}))
	defer rd2.Close()
	var back *kgo.Record
	for back == nil {
		rd2.PollFetches(ctx).EachRecord(func(r *kgo.Record) { back = r })
	}
	record("p4_old_createtime_kept", back.Timestamp.UTC().Equal(old))
	adm.DeleteTopics(ctx, topic)
}

// P5: OffsetCommit to an empty group with generation -1; a later group member starts there.
func p5(ctx context.Context) {
	cl := client()
	defer cl.Close()
	group := uniq("p5-group")
	req := kmsg.NewPtrOffsetCommitRequest()
	req.Group = group
	req.Generation = -1
	t := kmsg.NewOffsetCommitRequestTopic()
	t.Topic = "refunds.v1"
	for p := int32(0); p < 3; p++ {
		pp := kmsg.NewOffsetCommitRequestTopicPartition()
		pp.Partition = p
		pp.Offset = 100 + int64(p)
		pp.Metadata = kmsg.StringPtr("seeded-by-p5")
		t.Partitions = append(t.Partitions, pp)
	}
	req.Topics = append(req.Topics, t)
	resp, err := req.RequestWith(ctx, cl)
	must(err)
	errs := []string{}
	for _, t := range resp.Topics {
		for _, p := range t.Partitions {
			if e := kerr.ErrorForCode(p.ErrorCode); e != nil {
				errs = append(errs, e.Error())
			}
		}
	}
	record("p5_raw_offsetcommit_gen-1_errors", errs)
	adm := kadm.NewClient(cl)
	got, err := adm.FetchOffsets(ctx, group)
	must(err)
	o, _ := got.Lookup("refunds.v1", 1)
	record("p5_fetched_offset_p1", o.At)
	record("p5_fetched_metadata_p1", o.Metadata)
	// a franz-go group consumer joins and starts at the committed offsets
	first := map[int32]int64{}
	c := client(kgo.ConsumerGroup(group), kgo.ConsumeTopics("refunds.v1"), kgo.DisableAutoCommit())
	deadline := time.Now().Add(30 * time.Second)
	for len(first) < 3 && time.Now().Before(deadline) {
		c.PollFetches(ctx).EachRecord(func(r *kgo.Record) {
			if _, ok := first[r.Partition]; !ok {
				first[r.Partition] = r.Offset
			}
		})
	}
	c.Close()
	record("p5_member_first_offsets", first)
	record("p5_group", group)
}

// P7: the built-in registry's FULL check and enum defaults (H1e).
func p7() {
	subj := uniq("p7") + "-value"
	enum := func(symbols string, def string) string {
		d := ""
		if def != "" {
			d = `,"default":"` + def + `"`
		}
		return `{"type":"record","name":"P7","fields":[{"name":"channel","type":{"type":"enum","name":"Channel","symbols":[` + symbols + `]` + d + `}}]}`
	}
	reg := func(s string) (int, string) {
		code, out := sr("POST", "/subjects/"+subj+"/versions", map[string]string{"schema": s})
		return code, strings.TrimSpace(string(out))
	}
	c, o := reg(enum(`"WEB","KIOSK"`, ""))
	record("p7_v1", fmt.Sprint(c, " ", o))
	c, o2 := sr("PUT", "/config/"+subj, map[string]string{"compatibility": "FULL"})
	record("p7_set_full", fmt.Sprint(c, " ", strings.TrimSpace(string(o2))))
	c, o = reg(enum(`"WEB","KIOSK","PARTNER_COURIER"`, ""))
	record("p7_add_symbol_no_default", fmt.Sprint(c, " ", o))
	c, o = reg(enum(`"WEB","KIOSK"`, "WEB"))
	record("p7_add_default", fmt.Sprint(c, " ", o))
	c, o = reg(enum(`"WEB","KIOSK","PARTNER_COURIER"`, "WEB"))
	record("p7_then_add_symbol", fmt.Sprint(c, " ", o))
	c, o3 := sr("GET", "/config/"+subj, nil)
	record("p7_config_after", fmt.Sprint(c, " ", strings.TrimSpace(string(o3))))
	// P6's subject lookup by id
	var id struct{ ID int }
	json.Unmarshal([]byte(o), &id)
	c, o4 := sr("GET", fmt.Sprintf("/schemas/ids/%d/versions", id.ID), nil)
	record("p6_schemas_ids_versions", fmt.Sprint(c, " ", strings.TrimSpace(string(o4))))
	c, o5 := sr("GET", "/schemas/ids/41/versions", nil)
	record("p6_id41_versions", fmt.Sprint(c, " ", strings.TrimSpace(string(o5))))
}

// P8, P8b: hamba/avro resolution of an enum symbol the reader lacks; truncation errors.
func p8() {
	writer := avro.MustParse(`{"type":"record","name":"Order","fields":[{"name":"id","type":"string"},{"name":"channel","type":{"type":"enum","name":"Channel","symbols":["WEB","KIOSK","PARTNER_COURIER"]}}]}`)
	reader := avro.MustParse(`{"type":"record","name":"Order","fields":[{"name":"id","type":"string"},{"name":"channel","type":{"type":"enum","name":"Channel","symbols":["WEB","KIOSK"]}}]}`)
	type Order struct {
		ID      string `avro:"id"`
		Channel string `avro:"channel"`
	}
	web, _ := avro.Marshal(writer, Order{"O-1", "WEB"})
	pc, _ := avro.Marshal(writer, Order{"O-2", "PARTNER_COURIER"})
	_, err := avro.NewSchemaCompatibility().Resolve(reader, writer)
	record("p8_resolve_error", fmt.Sprint(err))
	var v Order
	// naive: decode with the reader schema directly (no resolution)
	record("p8_naive_web", fmt.Sprint(avro.Unmarshal(reader, web, &v)))
	record("p8_naive_partner_courier", fmt.Sprint(avro.Unmarshal(reader, pc, &v)))
	// with the writer schema it decodes
	record("p8_writer_partner_courier", fmt.Sprint(avro.Unmarshal(writer, pc, &v), " ", v.Channel))
	// reader with the symbol added
	reader2 := avro.MustParse(`{"type":"record","name":"Order","fields":[{"name":"id","type":"string"},{"name":"channel","type":{"type":"enum","name":"Channel","symbols":["WEB","KIOSK","PARTNER_COURIER"]}}]}`)
	rs, err := avro.NewSchemaCompatibility().Resolve(reader2, writer)
	if err == nil {
		err = avro.Unmarshal(rs, pc, &v)
	}
	record("p8_reader_with_symbol", fmt.Sprint(err, " ", v.Channel))
	// P8b: truncated inside the string length prefix of a long string
	long, _ := avro.Marshal(writer, Order{strings.Repeat("x", 300), "WEB"}) // length 300 -> 2-byte zigzag varint
	cut := long[:1]
	record("p8b_truncated_in_length_prefix", fmt.Sprint(avro.Unmarshal(writer, cut, &v)))
	record("p8b_truncated_in_string", fmt.Sprint(avro.Unmarshal(writer, long[:20], &v)))
	// trailing bytes after a complete record: Unmarshal ignores them?
	trail := append(append([]byte{}, web...), 0x02, 0x41)
	record("p8b_trailing_bytes_unmarshal", fmt.Sprint(avro.Unmarshal(writer, trail, &v)))
	// a house check: re-encode and compare length
	re, _ := avro.Marshal(writer, v)
	record("p8b_reencode_detects_trailing", len(re) != len(trail))
	// a record cut after its first field but at a field boundary: enum missing
	idOnly, _ := avro.Marshal(avro.MustParse(`{"type":"record","name":"X","fields":[{"name":"id","type":"string"}]}`), map[string]any{"id": "O-3"})
	record("p8b_cut_at_field_boundary", fmt.Sprint(avro.Unmarshal(writer, idOnly, &v)))
}

// P10: what the builder may and may not do; ACL removal takes effect on produce.
func p10(ctx context.Context) {
	b := client()
	defer b.Close()
	adm := kadm.NewClient(b)
	topic := uniq("p10-topic")
	r, err := adm.CreateTopic(ctx, 2, 1, nil, topic)
	record("p10_builder_create_topic", fmt.Sprint(err, r.Err))
	ar, err := adm.AlterTopicConfigs(ctx, []kadm.AlterConfig{{Name: "retention.ms", Value: kmsg.StringPtr("-1")}}, topic)
	record("p10_builder_alter_topic_config", fmt.Sprint(err, " ", firstAlterErr(ar)))
	record("p10_builder_produce", fmt.Sprint(b.ProduceSync(ctx, &kgo.Record{Topic: topic, Value: []byte("a")}).FirstErr()))
	g := uniq("p10-group")
	cr, err := adm.CommitOffsets(ctx, g, kadm.OffsetsFromRecords(kgo.Record{Topic: topic, Partition: 0, Offset: 0}))
	record("p10_builder_commit_group", fmt.Sprint(err, " ", cr.Error()))
	dg, err := adm.DeleteGroups(ctx, g)
	record("p10_builder_delete_group", fmt.Sprint(err, " ", dg.Error()))
	// negatives
	ub := kadm.UpsertSCRAM{User: "mallory", Mechanism: kadm.ScramSha256, Iterations: 4096, Password: "x"}
	us, err := adm.AlterUserSCRAMs(ctx, nil, []kadm.UpsertSCRAM{ub})
	record("p10_builder_create_user", fmt.Sprint(err, " ", firstScramErr(us)))
	acl := kadm.NewACLs().Allow("User:mallory").Topics("*").Operations(kadm.OpAll).ResourcePatternType(kadm.ACLPatternLiteral)
	ac, err := adm.CreateACLs(ctx, acl)
	record("p10_builder_create_acl", fmt.Sprint(err, " ", firstACLErr(ac)))
	bc, err := adm.AlterBrokerConfigs(ctx, []kadm.AlterConfig{{Name: "log_retention_ms", Value: kmsg.StringPtr("1000")}})
	record("p10_builder_alter_broker_config", fmt.Sprint(err, " ", firstAlterErr(bc)))
	code, out := sr("PUT", "/mode", map[string]string{"mode": "IMPORT"})
	record("p10_builder_registry_mode_import", fmt.Sprint(code, " ", strings.TrimSpace(string(out))))
	code, out = sr("PUT", "/config", map[string]string{"compatibility": "NONE"})
	record("p10_builder_registry_global_config", fmt.Sprint(code, " ", strings.TrimSpace(string(out))))
	subj := uniq("p10") + "-value"
	code, out = sr("POST", "/subjects/"+subj+"/versions", map[string]string{"schema": `{"type":"string"}`})
	record("p10_builder_register", fmt.Sprint(code, " ", strings.TrimSpace(string(out))))
	code, out = sr("PUT", "/config/"+subj, map[string]string{"compatibility": "FULL"})
	record("p10_builder_subject_compat", fmt.Sprint(code, " ", strings.TrimSpace(string(out))))
	code, out = sr("DELETE", "/subjects/"+subj+"?permanent=false", nil)
	record("p10_builder_delete_subject", fmt.Sprint(code, " ", strings.TrimSpace(string(out))))
	// the verifier removes the builder's WRITE on this topic: the next produce
	vu, vp := os.Getenv("VKAFKA_USER"), os.Getenv("VKAFKA_PASSWORD")
	if vu != "" {
		v, err := kgo.NewClient(kgo.SeedBrokers(strings.Split(env("KAFKA_BROKERS", "127.0.0.1:9092"), ",")...),
			kgo.SASL(scram.Auth{User: vu, Pass: vp}.AsSha256Mechanism()))
		must(err)
		vadm := kadm.NewClient(v)
		// the builder's grant is on "*" (ALL); a DENY WRITE on the topic for User:builder
		deny := kadm.NewACLs().Deny("User:"+os.Getenv("KAFKA_USER")).Topics(topic).Operations(kadm.OpWrite).
			ResourcePatternType(kadm.ACLPatternLiteral)
		dr, err := vadm.CreateACLs(ctx, deny)
		record("p10_verifier_deny_write", fmt.Sprint(err, " ", firstACLErr(dr)))
		t0 := time.Now()
		perr := b.ProduceSync(ctx, &kgo.Record{Topic: topic, Value: []byte("b")}).FirstErr()
		record("p10_builder_produce_after_deny", fmt.Sprint(perr))
		record("p10_produce_after_deny_ms", time.Since(t0).Milliseconds())
		// and the same client keeps failing (no cached authorization)
		record("p10_builder_produce_after_deny_again", fmt.Sprint(b.ProduceSync(ctx, &kgo.Record{Topic: topic, Value: []byte("c")}).FirstErr()))
		vadm.DeleteACLs(ctx, kadm.NewACLs().Deny("User:"+os.Getenv("KAFKA_USER")).Topics(topic).Operations(kadm.OpWrite).
			ResourcePatternType(kadm.ACLPatternLiteral))
		v.Close()
	}
	dt, err := adm.DeleteTopics(ctx, topic)
	record("p10_builder_delete_topic", fmt.Sprint(err, " ", dt.Error()))
}

func firstAlterErr(r kadm.AlterConfigsResponses) string {
	for _, x := range r {
		if x.Err != nil {
			return x.Err.Error()
		}
	}
	return "<nil>"
}
func firstScramErr(r kadm.AlteredUserSCRAMs) string {
	for _, x := range r {
		if x.Err != nil {
			return x.Err.Error()
		}
	}
	return "<nil>"
}
func firstACLErr(r kadm.CreateACLsResults) string {
	for _, x := range r {
		if x.Err != nil {
			return x.Err.Error()
		}
	}
	return "<nil>"
}

// P12: a builder connection locks the sink table; a first member's batch blocks; a second member
// joins. Variants: "polled" (franz-go autocommit of polled offsets), "marks" (AutoCommitMarks,
// mark after the handler), "runner" (BlockRebalanceOnPoll, commit after the handler, commit
// marked on revoke). Counts rows per record id after the lock is released.
func p12(ctx context.Context, args []string) {
	for _, variant := range args {
		dups, rows, n := p12once(ctx, variant)
		record("p12_"+variant, fmt.Sprintf("records %d, rows %d, duplicated ids %d", n, rows, dups))
	}
}

func p12once(ctx context.Context, variant string) (int, int, int) {
	cl := client(kgo.RecordPartitioner(kgo.ManualPartitioner()))
	adm := kadm.NewClient(cl)
	topic := uniq("p12")
	r, err := adm.CreateTopic(ctx, 4, 1, nil, topic)
	must(err)
	must(r.Err)
	const n = 400
	recs := make([]*kgo.Record, n)
	for i := range recs {
		recs[i] = &kgo.Record{Topic: topic, Partition: int32(i % 4), Value: []byte(fmt.Sprint(i))}
	}
	must(cl.ProduceSync(ctx, recs...).FirstErr())
	cl.Close()
	conn, err := pgx.Connect(ctx, "")
	must(err)
	defer conn.Close(ctx)
	table := strings.ReplaceAll(topic, "-", "_")
	_, err = conn.Exec(ctx, "CREATE TABLE "+table+" (rid int, member text)")
	must(err)
	tx, err := conn.Begin(ctx)
	must(err)
	_, err = tx.Exec(ctx, "LOCK TABLE "+table+" IN SHARE ROW EXCLUSIVE MODE")
	must(err)

	group := topic + "-g"
	var stop atomic.Bool
	var wg sync.WaitGroup
	member := func(name string) {
		defer wg.Done()
		o := []kgo.Opt{kgo.ConsumerGroup(group), kgo.ConsumeTopics(topic), kgo.FetchMaxBytes(2000),
			kgo.OnPartitionsAssigned(func(_ context.Context, _ *kgo.Client, m map[string][]int32) {
				logf("p12 %s member %s assigned %v", variant, name, m[topic])
			}),
			kgo.OnPartitionsLost(func(_ context.Context, _ *kgo.Client, m map[string][]int32) {
				logf("p12 %s member %s lost %v", variant, name, m[topic])
			})}
		if variant != "runner" {
			o = append(o, kgo.OnPartitionsRevoked(func(_ context.Context, _ *kgo.Client, m map[string][]int32) {
				logf("p12 %s member %s revoked %v", variant, name, m[topic])
			}))
		}
		switch variant {
		case "marks":
			o = append(o, kgo.AutoCommitMarks())
		case "runner":
			o = append(o, kgo.DisableAutoCommit(), kgo.BlockRebalanceOnPoll(),
				kgo.OnPartitionsRevoked(func(ctx context.Context, c *kgo.Client, m map[string][]int32) {
					logf("p12 runner member %s revoked %v, commit err=%v", name, m[topic], c.CommitMarkedOffsets(ctx))
				}))
		}
		c := client(o...)
		defer c.Close()
		db, err := pgx.Connect(ctx, "")
		must(err)
		defer db.Close(ctx)
		for !stop.Load() {
			pctx, cancel := context.WithTimeout(ctx, time.Second)
			fs := c.PollRecords(pctx, 1000)
			cancel()
			if n := len(fs.Records()); n > 0 {
				logf("p12 %s member %s polled %d records", variant, name, n)
			}
			for _, rec := range fs.Records() {
				var id int
				fmt.Sscan(string(rec.Value), &id)
				if _, err := db.Exec(ctx, "INSERT INTO "+table+" VALUES ($1, $2)", id, name); err != nil {
					logf("p12 insert error %v", err)
					must(err)
				}
				if variant != "polled" {
					c.MarkCommitRecords(rec)
				}
			}
			if variant == "runner" {
				if n := len(fs.Records()); n > 0 {
					logf("p12 runner member %s commit after %d records: err=%v", name, n, c.CommitMarkedOffsets(ctx))
				}
				c.AllowRebalance()
			}
		}
		if variant == "runner" {
			c.CommitMarkedOffsets(ctx)
		}
	}
	wg.Add(1)
	go member("A")
	time.Sleep(4 * time.Second) // A joined, polled a batch, blocks on the lock
	wg.Add(1)
	go member("B")
	time.Sleep(8 * time.Second) // B joins; the group rebalances while A is blocked
	must(tx.Commit(ctx))        // release
	time.Sleep(10 * time.Second)
	stop.Store(true)
	wg.Wait()
	var rows, dups int
	must(conn.QueryRow(ctx, "SELECT count(*), (SELECT count(*) FROM (SELECT rid FROM "+table+" GROUP BY rid HAVING count(*) > 1) d) FROM "+table).Scan(&rows, &dups))
	var byMember string
	conn.QueryRow(ctx, "SELECT string_agg(member || '=' || c, ' ') FROM (SELECT member, count(*) c FROM "+table+" GROUP BY member ORDER BY member) x").Scan(&byMember)
	logf("p12 %s rows by member: %s", variant, byMember)
	conn.Exec(ctx, "DROP TABLE "+table)
	return dups, rows, n
}

// P13: a consumer of two topics; the builder deletes one; does the other keep flowing?
func p13(ctx context.Context) {
	cl := client()
	adm := kadm.NewClient(cl)
	a, b := uniq("p13-a"), uniq("p13-b")
	for _, t := range []string{a, b} {
		r, err := adm.CreateTopic(ctx, 1, 1, nil, t)
		must(err)
		must(r.Err)
		must(cl.ProduceSync(ctx, &kgo.Record{Topic: t, Value: []byte("before")}).FirstErr())
	}
	var logs bytes.Buffer
	var mu sync.Mutex
	logger := kgo.BasicLogger(&lockedWriter{&logs, &mu}, kgo.LogLevelInfo, nil)
	c := client(kgo.ConsumerGroup(uniq("p13-g")), kgo.ConsumeTopics(a, b), kgo.WithLogger(logger))
	defer c.Close()
	seen := map[string]int{}
	var fetchErrs []string
	poll := func(d time.Duration) {
		end := time.Now().Add(d)
		for time.Now().Before(end) {
			pctx, cancel := context.WithTimeout(ctx, time.Second)
			fs := c.PollFetches(pctx)
			cancel()
			fs.EachError(func(t string, p int32, err error) {
				if !errors.Is(err, context.DeadlineExceeded) {
					fetchErrs = append(fetchErrs, fmt.Sprintf("%s/%d: %v", t, p, err))
				}
			})
			fs.EachRecord(func(r *kgo.Record) { seen[r.Topic+":"+string(r.Value)]++ })
		}
	}
	poll(6 * time.Second)
	dr, err := adm.DeleteTopics(ctx, a)
	record("p13_builder_delete_topic", fmt.Sprint(err, " ", dr.Error()))
	time.Sleep(time.Second)
	must(cl.ProduceSync(ctx, &kgo.Record{Topic: b, Value: []byte("after")}).FirstErr())
	poll(20 * time.Second)
	record("p13_seen", seen)
	record("p13_other_topic_progress_after_delete", seen[b+":after"] == 1)
	if len(fetchErrs) > 5 {
		fetchErrs = fetchErrs[:5]
	}
	record("p13_fetch_errors", fetchErrs)
	mu.Lock()
	lines := []string{}
	for _, l := range strings.Split(logs.String(), "\n") {
		if strings.Contains(l, "UNKNOWN_TOPIC") || strings.Contains(strings.ToLower(l), "unknown topic") {
			lines = append(lines, l)
		}
	}
	mu.Unlock()
	record("p13_unknown_topic_log_lines", len(lines))
	if len(lines) > 0 {
		record("p13_unknown_topic_log_example", lines[0])
	}
	adm.DeleteTopics(ctx, b)
	cl.Close()
}

type lockedWriter struct {
	b  *bytes.Buffer
	mu *sync.Mutex
}

func (w *lockedWriter) Write(p []byte) (int, error) {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.b.Write(p)
}
