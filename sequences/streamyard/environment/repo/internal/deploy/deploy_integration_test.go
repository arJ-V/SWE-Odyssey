//go:build integration

package deploy

// Deploy's components against a real Postgres and an in-memory Kafka cluster (go test -tags
// integration, libpq's environment pointing at a database the test may create a schema in). The
// environment starts as a release would find it: the repository's migrations applied and
// recorded, as the restored database holds them. Each test deploys a small tree of its own on top.

import (
	"context"
	"fmt"
	"math/rand"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume/consumetest"
)

type deployTest struct {
	t    *testing.T
	env  *Env
	out  *strings.Builder
	kafk *consumetest.Cluster
}

// newDeployTest returns an Env on a fresh schema holding the repository's migrations (recorded
// in schema_migrations) and on an in-memory cluster, for a tree at a temporary root that starts
// with the repository's migrations and sum and nothing else.
func newDeployTest(t *testing.T) *deployTest {
	t.Helper()
	return newDeployTestOn(t, true)
}

// newDeployTestOn is newDeployTest; with migrated false the schema starts empty, as a database
// that has never been deployed to.
func newDeployTestOn(t *testing.T, migrated bool) *deployTest {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_deploy_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
	admin, err := pgxpool.New(ctx, "")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+schema); err != nil {
		admin.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = admin.Exec(context.Background(), "DROP SCHEMA "+schema+" CASCADE")
		admin.Close()
	})
	cfg, err := pgxpool.ParseConfig("")
	if err != nil {
		t.Fatal(err)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	ms, err := LoadMigrations(testRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	files := map[string]string{}
	for _, m := range ms {
		files[m.Path] = m.SQL
	}
	sum, err := os.ReadFile(testRepoRoot + "/" + SumPath)
	if err != nil {
		t.Fatal(err)
	}
	files[SumPath] = string(sum)
	writeFiles(t, root, files)
	for _, m := range ms {
		if !migrated {
			break
		}
		if m.Name == ms[0].Name {
			if _, err := pool.Exec(ctx, `CREATE TABLE schema_migrations (
    version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())`); err != nil {
				t.Fatal(err)
			}
		}
		if _, err := pool.Exec(ctx, m.SQL); err != nil {
			t.Fatalf("%s: %v", m.Name, err)
		}
		if _, err := pool.Exec(ctx, `INSERT INTO schema_migrations (version, checksum) VALUES ($1, $2)`, m.Name, m.Checksum); err != nil {
			t.Fatal(err)
		}
	}
	c := consumetest.New(t, nil)
	cl := c.Client(t)
	out := &strings.Builder{}
	return &deployTest{t: t, out: out, kafk: c, env: &Env{Root: root, Out: out, Pool: pool, Admin: kadm.NewClient(cl), Client: cl}}
}

func (d *deployTest) write(files map[string]string) { writeFiles(d.t, d.env.Root, files) }

// migration adds the next migration to the tree and sums it, as `streamctl db sum` would.
func (d *deployTest) migration(name, sql string) string {
	d.t.Helper()
	ms, err := LoadMigrations(d.env.Root)
	if err != nil {
		d.t.Fatal(err)
	}
	file := fmt.Sprintf("%04d_%s.sql", len(ms)+1, name)
	d.write(map[string]string{MigrationsDir + "/" + file: sql})
	if err := WriteSum(d.env.Root); err != nil {
		d.t.Fatal(err)
	}
	return file
}

func (d *deployTest) count(sql string, args ...any) int {
	d.t.Helper()
	var n int
	if err := d.env.Pool.QueryRow(context.Background(), sql, args...).Scan(&n); err != nil {
		d.t.Fatal(err)
	}
	return n
}

func (d *deployTest) refused(err error, want string) {
	d.t.Helper()
	if err == nil {
		d.t.Fatalf("deployed; want a refusal saying %q", want)
	}
	if !strings.Contains(err.Error(), want) {
		d.t.Fatalf("%q, want it to say %q", err, want)
	}
}

func TestMigrateWithNothingPending(t *testing.T) {
	d := newDeployTest(t)
	if err := d.env.Migrate(context.Background()); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(d.out.String(), "applied") {
		t.Fatalf("applied something: %s", d.out.String())
	}
}

func TestMigrateAppliesAndRecordsANewMigration(t *testing.T) {
	d := newDeployTest(t)
	file := d.migration("orders_gift_wrap", "ALTER TABLE orders ADD COLUMN gift_wrap boolean NOT NULL DEFAULT false;\n")
	if err := d.env.Migrate(context.Background()); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(d.out.String(), "deploy: migrate: applied "+file) {
		t.Errorf("output %q", d.out.String())
	}
	if d.count(`SELECT count(*) FROM schema_migrations WHERE version = $1`, file) != 1 {
		t.Fatal("not recorded in schema_migrations")
	}
	if d.count(`SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'orders' AND column_name = 'gift_wrap'`) != 1 {
		t.Fatal("the column is not there")
	}
	d.out.Reset()
	if err := d.env.Migrate(context.Background()); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(d.out.String(), "applied") {
		t.Fatalf("a second deploy applied it again: %s", d.out.String())
	}
}

func TestMigrateRefusesAMigrationThatDoesNotMatchTheSum(t *testing.T) {
	d := newDeployTest(t)
	file := d.migration("orders_gift_wrap", "ALTER TABLE orders ADD COLUMN gift_wrap boolean;\n")
	d.write(map[string]string{MigrationsDir + "/" + file: "ALTER TABLE orders ADD COLUMN gift_wrap text;\n"})
	d.refused(d.env.Migrate(context.Background()), "does not match db/migrations.sum (streamctl db sum)")
	if d.count(`SELECT count(*) FROM schema_migrations WHERE version = $1`, file) != 0 {
		t.Fatal("applied anyway")
	}
}

func TestMigrateRefusesAnAppliedMigrationThatChanged(t *testing.T) {
	d := newDeployTest(t)
	ms, _ := LoadMigrations(d.env.Root)
	first := ms[0]
	d.write(map[string]string{first.Path: first.SQL + "\n-- tidied\n"})
	if err := WriteSum(d.env.Root); err != nil {
		t.Fatal(err)
	}
	d.refused(d.env.Migrate(context.Background()), "was applied and has changed since; applied migrations are never edited")
}

// A failing migration is rolled back whole and not recorded; the error says the order a deploy
// runs things in, since the usual cause is rows a pre-phase step should have fixed first.
func TestAFailingMigrationIsRolledBack(t *testing.T) {
	d := newDeployTest(t)
	file := d.migration("broken", "CREATE TABLE gift_cards (code text PRIMARY KEY);\nALTER TABLE no_such_table ADD COLUMN x int;\n")
	err := d.env.Migrate(context.Background())
	d.refused(err, file)
	d.refused(err, "a deploy runs pre-phase ops steps, then migrations, then the other ops steps")
	if d.count(`SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'gift_cards'`) != 0 {
		t.Fatal("half a migration stayed")
	}
	if d.count(`SELECT count(*) FROM schema_migrations WHERE version = $1`, file) != 0 {
		t.Fatal("a failed migration was recorded")
	}
}

// A unique index cannot be built over duplicates: the step that removes them runs in the pre
// phase, before the migration that adds the index, in the same deploy.
// An empty database gets every migration, then the pre-phase steps, which need its tables.
func TestMigrateAnEmptyDatabase(t *testing.T) {
	d := newDeployTestOn(t, false)
	ctx := context.Background()
	d.write(map[string]string{"deploy/ops/0901_seed_note_test.yaml": `kind: sql
phase: pre
description: a pre step on a database that has no ledger table yet
sql: UPDATE service_state SET paused = paused
`})
	if err := d.env.Migrate(ctx); err != nil {
		t.Fatal(err)
	}
	ms, err := LoadMigrations(d.env.Root)
	if err != nil {
		t.Fatal(err)
	}
	if n := d.count(`SELECT count(*) FROM schema_migrations`); n != len(ms) {
		t.Fatalf("%d migrations recorded, want %d", n, len(ms))
	}
	if d.count(`SELECT count(*) FROM ops_applied WHERE name = '0901_seed_note_test' AND phase = 'pre'`) != 1 {
		t.Fatal("the pre step did not run after the migrations")
	}
	out := d.out.String()
	if strings.Index(out, "ops: applied 0901_seed_note_test (sql, pre)") < strings.Index(out, "migrate: applied "+ms[len(ms)-1].Name) {
		t.Fatalf("order on an empty database:\n%s", out)
	}
}

func TestPrePhaseStepsRunBeforeMigrations(t *testing.T) {
	d := newDeployTest(t)
	ctx := context.Background()
	d.migration("gift_card_loads_test", "CREATE TABLE gift_card_loads_test (id bigserial PRIMARY KEY, load_id text NOT NULL, amount_minor bigint NOT NULL);\n")
	if err := d.env.Migrate(ctx); err != nil {
		t.Fatal(err)
	}
	if _, err := d.env.Pool.Exec(ctx, `INSERT INTO gift_card_loads_test (load_id, amount_minor) VALUES
  ('L-40401', 500), ('L-40401', 500), ('L-40402', 700)`); err != nil {
		t.Fatal(err)
	}
	d.out.Reset()
	file := d.migration("gift_card_loads_unique_test", "CREATE UNIQUE INDEX gift_card_loads_test_load_idx ON gift_card_loads_test (load_id);\n")
	d.write(map[string]string{"deploy/ops/0901_dedupe_loads_test.yaml": `kind: sql
phase: pre
description: keep the first row of each load id
sql: DELETE FROM gift_card_loads_test r USING gift_card_loads_test o WHERE r.load_id = o.load_id AND r.id > o.id
`, "deploy/ops/0902_note_test.yaml": `kind: sql
description: a post step, not run by migrate
sql: UPDATE gift_card_loads_test SET amount_minor = amount_minor
`})
	if err := d.env.Migrate(ctx); err != nil {
		t.Fatal(err)
	}
	if d.count(`SELECT count(*) FROM gift_card_loads_test`) != 2 {
		t.Fatal("duplicates left")
	}
	if d.count(`SELECT count(*) FROM ops_applied WHERE name = '0901_dedupe_loads_test' AND phase = 'pre' AND kind = 'sql'`) != 1 {
		t.Fatal("the pre step is not recorded")
	}
	if d.count(`SELECT count(*) FROM ops_applied WHERE name = '0902_note_test'`) != 0 {
		t.Fatal("migrate ran a post step")
	}
	out := d.out.String()
	if strings.Index(out, "ops: applied 0901_dedupe_loads_test (sql, pre)") > strings.Index(out, "migrate: applied "+file) {
		t.Fatalf("order of the deploy:\n%s", out)
	}
	d.out.Reset()
	if err := d.env.Ops(ctx); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(d.out.String(), "ops: applied 0902_note_test (sql, post)") || strings.Contains(d.out.String(), "0901") {
		t.Fatalf("ops after migrate: %s", d.out.String())
	}
}

func TestOpsRunsEachStepOnceInNumberOrder(t *testing.T) {
	d := newDeployTest(t)
	ctx := context.Background()
	d.write(map[string]string{
		"deploy/ops/0911_second.yaml": "kind: sql\ndescription: second\nsql: INSERT INTO fulfilment_channels (code, description) VALUES ('B', 'b')\n",
		"deploy/ops/0910_first.yaml":  "kind: sql\ndescription: first\nsql: INSERT INTO fulfilment_channels (code, description) VALUES ('A', 'a')\n",
		"deploy/ops/0912_pause.yaml":  "kind: service.pause\ndescription: hold sy-test while its table is rebuilt\nservice: sy-test\n",
	})
	if err := d.env.Ops(ctx); err != nil {
		t.Fatal(err)
	}
	out := d.out.String()
	if !(strings.Index(out, "0910_first") < strings.Index(out, "0911_second") && strings.Index(out, "0911_second") < strings.Index(out, "0912_pause")) {
		t.Fatalf("not in number order:\n%s", out)
	}
	if d.count(`SELECT count(*) FROM ops_applied`) != 3 {
		t.Fatal("not all recorded")
	}
	var checksum, applied string
	if err := d.env.Pool.QueryRow(ctx, `SELECT checksum, description FROM ops_applied WHERE number = 910`).Scan(&checksum, &applied); err != nil {
		t.Fatal(err)
	}
	if checksum == "" || applied != "first" {
		t.Fatalf("row of 0910: checksum %q description %q", checksum, applied)
	}
	if d.count(`SELECT count(*) FROM service_state WHERE service = 'sy-test' AND paused AND changed_by = '0912_pause'`) != 1 {
		t.Fatal("sy-test is not paused by 0912_pause")
	}
	d.out.Reset()
	if err := d.env.Ops(ctx); err != nil {
		t.Fatal(err)
	}
	if d.out.String() != "deploy: ops: nothing pending\n" {
		t.Fatalf("second deploy: %q", d.out.String())
	}
	if d.count(`SELECT count(*) FROM fulfilment_channels`) != 2 {
		t.Fatal("a step ran twice")
	}
	d.write(map[string]string{"deploy/ops/0913_resume.yaml": "kind: service.resume\ndescription: sy-test may run again\nservice: sy-test\n"})
	if err := d.env.Ops(ctx); err != nil {
		t.Fatal(err)
	}
	if d.count(`SELECT count(*) FROM service_state WHERE service = 'sy-test' AND NOT paused`) != 1 {
		t.Fatal("sy-test still paused")
	}
}

func TestOpsRefusals(t *testing.T) {
	d := newDeployTest(t)
	ctx := context.Background()
	d.write(map[string]string{"deploy/ops/0920_a.yaml": "kind: sql\ndescription: a\nsql: SELECT 1\n"})
	if err := d.env.Ops(ctx); err != nil {
		t.Fatal(err)
	}
	// An applied step edited afterwards.
	d.write(map[string]string{"deploy/ops/0920_a.yaml": "kind: sql\ndescription: a, edited\nsql: SELECT 1\n"})
	d.refused(d.env.Ops(ctx), "was applied on")
	d.write(map[string]string{"deploy/ops/0920_a.yaml": "kind: sql\ndescription: a\nsql: SELECT 1\n"})
	// A new step numbered below the highest applied one.
	d.write(map[string]string{"deploy/ops/0919_late.yaml": "kind: sql\ndescription: late\nsql: SELECT 1\n"})
	d.refused(d.env.Ops(ctx), "is at or below the highest applied step 0920_a")
	if err := os.Remove(d.env.Root + "/deploy/ops/0919_late.yaml"); err != nil {
		t.Fatal(err)
	}
	// A step that fails is not recorded, and the deploy stops there.
	d.write(map[string]string{
		"deploy/ops/0921_fails.yaml": "kind: sql\ndescription: fails\nsql: UPDATE no_such_table SET x = 1\n",
		"deploy/ops/0922_after.yaml": "kind: sql\ndescription: after\nsql: SELECT 1\n",
	})
	d.refused(d.env.Ops(ctx), "deploy: ops step 0921_fails (sql)")
	if d.count(`SELECT count(*) FROM ops_applied WHERE number IN (921, 922)`) != 0 {
		t.Fatal("recorded a failed step or ran past it")
	}
}

func TestLiveStepsOnTheCluster(t *testing.T) {
	d := newDeployTest(t)
	ctx := context.Background()
	c := d.kafk
	c.CreateTopic(t, "payments.v1", 2, map[string]string{"retention.ms": "-1"})
	c.CreateTopic(t, "orders.v2", 1, nil)
	c.ProduceN(t, "payments.v1", 0, 5, consumetest.Values("p0-"))
	c.ProduceN(t, "payments.v1", 1, 3, consumetest.Values("p1-"))
	c.Seed(t, "payments-sink", "payments.v1", map[int32]int64{0: 5, 1: 3}, "")
	c.Seed(t, "retired-sink", "orders.v2", map[int32]int64{0: 0}, "")
	if _, err := d.env.Pool.Exec(ctx, `INSERT INTO topic_owners (topic, owner) VALUES ('orders.v2', 'streaming-data')`); err != nil {
		t.Fatal(err)
	}
	d.write(map[string]string{
		"deploy/ops/0930_retention.yaml":  "kind: topic.config\ndescription: keep payments 90 days\ntopic: payments.v1\nconfigs:\n  retention.ms: \"7776000000\"\n",
		"deploy/ops/0931_rewind.yaml":     "kind: group.seek\ndescription: re-read payments\ngroup: payments-sink\ntopics: [payments.v1]\nto: earliest\n",
		"deploy/ops/0932_pin.yaml":        "kind: group.seek\ndescription: partition 1 from offset 2\ngroup: payments-sink\ntopics: [payments.v1]\nto_offsets:\n  payments.v1: {1: 2}\n",
		"deploy/ops/0933_drop_group.yaml": "kind: group.delete\ndescription: the retired sink's group\ngroup: retired-sink\n",
		"deploy/ops/0934_drop_topic.yaml": "kind: topic.delete\ndescription: retire orders.v2 in this test\ntopic: orders.v2\n",
	})
	if err := d.env.Ops(ctx); err != nil {
		t.Fatal(err)
	}
	if got := c.TopicConfig(t, "payments.v1", "retention.ms"); got != "7776000000" {
		t.Errorf("retention.ms %s", got)
	}
	if got := c.Committed(t, "payments-sink", "payments.v1"); got[0] != 0 || got[1] != 2 {
		t.Errorf("payments-sink committed %v, want partition 0 at its start and 1 at 2", got)
	}
	if meta := c.CommittedMetadata(t, "payments-sink", "payments.v1"); meta[1] != "0932_pin" {
		t.Errorf("seek metadata %v, want the step's name", meta)
	}
	topicsNow, err := d.env.Admin.ListTopics(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if topicsNow.Has("orders.v2") {
		t.Error("orders.v2 not deleted")
	}
	if d.count(`SELECT count(*) FROM topic_owners WHERE topic = 'orders.v2'`) != 0 {
		t.Error("the deleted topic is still owned")
	}
	groups, err := d.env.Admin.ListGroups(ctx)
	if err != nil {
		t.Fatal(err)
	}
	for _, g := range groups.Groups() {
		if g == "retired-sink" {
			t.Error("retired-sink not deleted")
		}
	}
}

// Offsets are only moved for a group nobody is consuming in: a running service would commit
// over them.
func TestGroupSeekRefusesAGroupWithMembers(t *testing.T) {
	d := newDeployTest(t)
	c := d.kafk
	c.CreateTopic(t, "refunds.v1", 1, nil)
	c.ProduceN(t, "refunds.v1", 0, 3, consumetest.Values("r"))
	member := c.Client(t, kgoGroup("refunds-sink", "refunds.v1")...)
	pctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	member.PollFetches(pctx)
	c.WaitMembers(t, "refunds-sink", 1, 5*time.Second)
	d.write(map[string]string{"deploy/ops/0940_rewind.yaml": "kind: group.seek\ndescription: rewind\ngroup: refunds-sink\ntopics: [refunds.v1]\nto: earliest\n"})
	d.refused(d.env.Ops(context.Background()), "group refunds-sink has 1 active member(s); stop its service before moving its offsets")
}

// kgoGroup are the options of a plain group member, standing in for a running service.
func kgoGroup(group, topic string) []kgo.Opt {
	return []kgo.Opt{kgo.ConsumerGroup(group), kgo.ConsumeTopics(topic), kgo.ConsumeResetOffset(kgo.NewOffset().AtStart())}
}

func catalog(topics string) string {
	return "defaults:\n  retention.ms: \"-1\"\n  segment.ms: \"2592000000\"\ntopics:\n" + topics + "retired: []\n"
}

func TestTopicsCreatesWhatTheTeamOwns(t *testing.T) {
	d := newDeployTest(t)
	ctx := context.Background()
	d.write(map[string]string{
		"topics/topics.yaml": catalog(`  - name: orders.v2
    partitions: 6
    configs:
      cleanup.policy: delete
  - name: inventory.test
    partitions: 2
    managed: false
    owner: stock-service
`),
		"deploy/dlq.yaml": "topics:\n  - group: orders-sink\n",
	})
	d.refused(d.env.Topics(ctx), "inventory.test is managed by stock-service and does not exist; it is theirs to create")
	d.kafk.CreateTopic(t, "inventory.test", 2, nil)
	if err := d.env.Topics(ctx); err != nil {
		t.Fatal(err)
	}
	live, err := d.env.Admin.ListTopics(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if !live.Has("orders.v2") || len(live["orders.v2"].Partitions) != 6 {
		t.Fatalf("orders.v2: %+v", live["orders.v2"])
	}
	if !live.Has("dlq.orders-sink") || len(live["dlq.orders-sink"].Partitions) != 1 {
		t.Fatalf("dlq.orders-sink: %+v", live["dlq.orders-sink"])
	}
	for k, want := range map[string]string{"retention.ms": "-1", "segment.ms": "2592000000", "cleanup.policy": "delete"} {
		if got := d.kafk.TopicConfig(t, "orders.v2", k); got != want {
			t.Errorf("orders.v2 %s = %q, want %q", k, got, want)
		}
	}
	if d.count(`SELECT count(*) FROM topic_owners WHERE owner = 'streaming-data' AND topic IN ('orders.v2', 'dlq.orders-sink')`) != 2 {
		t.Error("owners not recorded")
	}
	if d.count(`SELECT count(*) FROM topic_owners WHERE topic = 'inventory.test'`) != 0 {
		t.Error("another team's topic recorded as ours")
	}
	// A second deploy changes nothing and creates nothing.
	d.out.Reset()
	if err := d.env.Topics(ctx); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(d.out.String(), "created") || strings.Contains(d.out.String(), " = ") {
		t.Fatalf("second deploy: %s", d.out.String())
	}
}

func TestTopicsRealignsADriftedConfig(t *testing.T) {
	d := newDeployTest(t)
	ctx := context.Background()
	d.write(map[string]string{"topics/topics.yaml": catalog("  - name: refunds.v1\n    partitions: 3\n"), "deploy/dlq.yaml": "topics: []\n"})
	if err := d.env.Topics(ctx); err != nil {
		t.Fatal(err)
	}
	v := "604800000"
	if _, err := d.env.Admin.AlterTopicConfigs(ctx, []kadm.AlterConfig{{Op: kadm.SetConfig, Name: "retention.ms", Value: &v}}, "refunds.v1"); err != nil {
		t.Fatal(err)
	}
	d.out.Reset()
	if err := d.env.Topics(ctx); err != nil {
		t.Fatal(err)
	}
	if got := d.kafk.TopicConfig(t, "refunds.v1", "retention.ms"); got != "-1" {
		t.Fatalf("retention.ms %s after deploy, want -1", got)
	}
	if !strings.Contains(d.out.String(), "topics: refunds.v1: retention.ms = -1") {
		t.Errorf("output %q", d.out.String())
	}
}

func TestTopicsRefusals(t *testing.T) {
	ctx := context.Background()
	t.Run("repartition", func(t *testing.T) {
		d := newDeployTest(t)
		d.kafk.CreateTopic(t, "refunds.v1", 3, nil)
		d.write(map[string]string{"topics/topics.yaml": catalog("  - name: refunds.v1\n    partitions: 6\n"), "deploy/dlq.yaml": "topics: []\n"})
		d.refused(d.env.Topics(ctx), "refunds.v1 has 3 partitions, topics.yaml says 6; a deploy never repartitions a topic")
	})
	t.Run("another team's topic declared as ours", func(t *testing.T) {
		d := newDeployTest(t)
		d.kafk.CreateTopic(t, "inventory.test", 2, nil)
		if _, err := d.env.Pool.Exec(ctx, `INSERT INTO topic_owners (topic, owner) VALUES ('inventory.test', 'stock-service')`); err != nil {
			t.Fatal(err)
		}
		d.write(map[string]string{"topics/topics.yaml": catalog("  - name: inventory.test\n    partitions: 2\n"), "deploy/dlq.yaml": "topics: []\n"})
		d.refused(d.env.Topics(ctx), "inventory.test is managed by stock-service; declare managed: false")
	})
	t.Run("ours, neither declared nor retired", func(t *testing.T) {
		d := newDeployTest(t)
		d.kafk.CreateTopic(t, "orders.preview", 1, nil)
		if _, err := d.env.Pool.Exec(ctx, `INSERT INTO topic_owners (topic, owner) VALUES ('orders.preview', 'streaming-data')`); err != nil {
			t.Fatal(err)
		}
		d.write(map[string]string{"topics/topics.yaml": catalog(""), "deploy/dlq.yaml": "topics: []\n"})
		d.refused(d.env.Topics(ctx), "orders.preview exists and is ours, but topics.yaml neither declares nor retires it")
	})
	t.Run("retired but still there", func(t *testing.T) {
		d := newDeployTest(t)
		d.kafk.CreateTopic(t, "orders.preview", 1, nil)
		if _, err := d.env.Pool.Exec(ctx, `INSERT INTO topic_owners (topic, owner) VALUES ('orders.preview', 'streaming-data')`); err != nil {
			t.Fatal(err)
		}
		retired := strings.Replace(catalog(""), "retired: []\n", "retired:\n  - name: orders.preview\n    retired: \"2026-06\"\n", 1)
		d.write(map[string]string{"topics/topics.yaml": retired, "deploy/dlq.yaml": "topics: []\n"})
		d.refused(d.env.Topics(ctx), "orders.preview is retired in topics.yaml but still exists, and no pending ops step deletes it")
		d.write(map[string]string{"deploy/ops/0950_delete_preview.yaml": "kind: topic.delete\ndescription: retire orders.preview\ntopic: orders.preview\n"})
		if err := d.env.Topics(ctx); err != nil {
			t.Fatalf("with a pending delete: %v", err)
		}
	})
	t.Run("retired dead-letter topic that is gone", func(t *testing.T) {
		d := newDeployTest(t)
		d.write(map[string]string{"topics/topics.yaml": catalog(""), "deploy/dlq.yaml": "topics:\n  - group: old-sink\n    retired: true\n"})
		d.refused(d.env.Topics(ctx), "dlq.old-sink is registered as retired in deploy/dlq.yaml but does not exist")
	})
}
