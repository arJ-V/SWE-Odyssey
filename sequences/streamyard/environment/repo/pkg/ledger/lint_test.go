package ledger_test

import (
	"strings"
	"testing"
	"time"

	"streamyard/pkg/ledger"
)

// Lint against a small repository (testdata/lint: orders.v2 and payments.v1 owned, returns.v1
// owned by another team, orders.preview retired; sy-orders, sy-preview, sy-returns, sy-audit,
// sy-api; dead-letter topics of orders-sink and of the retired preview-sink).

const lintRepo = "testdata/lint"

func lintContext(t *testing.T) *ledger.Context {
	t.Helper()
	c, err := ledger.LoadContext(lintRepo)
	if err != nil {
		t.Fatal(err)
	}
	c.Now = time.Date(2026, 9, 15, 12, 0, 0, 0, time.UTC)
	return c
}

// lintSteps loads the given step files and lints them.
func lintSteps(t *testing.T, c *ledger.Context, files map[string]string) []ledger.Finding {
	t.Helper()
	steps, err := ledger.Load(repoWith(t, files))
	if err != nil {
		t.Fatal(err)
	}
	return ledger.Lint(steps, c)
}

func findingText(fs []ledger.Finding) string {
	var out []string
	for _, f := range fs {
		out = append(out, f.String())
	}
	return strings.Join(out, "\n")
}

func TestAReleaseLedgerLints(t *testing.T) {
	steps, err := ledger.Load(release)
	if err != nil {
		t.Fatal(err)
	}
	fs := ledger.Lint(steps, lintContext(t))
	if errs := ledger.Errors(fs); len(errs) != 0 {
		t.Errorf("the release's ledger has errors:\n%s", findingText(errs))
	}
	// payments.v1 keeps the catalog's retention.ms=-1: the step's value would not survive the next
	// deploy's topics component unless topics.yaml changes too.
	if got := findingText(fs); len(fs) != 1 || !strings.Contains(got, "0103_payments_retention: warning: topics/topics.yaml declares retention.ms=-1") {
		t.Errorf("findings:\n%s", got)
	}
}

func TestLintTopicSteps(t *testing.T) {
	fs := lintSteps(t, lintContext(t), map[string]string{
		"0801_returns_retention.yaml":  "kind: topic.config\ndescription: keep returns longer\ntopic: returns.v1\nconfigs: {retention.ms: \"100\"}\n",
		"0802_unknown_topic.yaml":      "kind: topic.config\ndescription: x\ntopic: prices.v1\nconfigs: {retention.ms: \"100\"}\n",
		"0803_bad_configs.yaml":        "kind: topic.config\ndescription: x\ntopic: orders.v2\nconfigs: {retention.ms: \"ten\", cleanup.policy: \"compact,keep\", min.cleanable.dirty.ratio: \"2\", partitions: \"12\", colour: blue}\n",
		"0804_dlq_retention.yaml":      "kind: topic.config\ndescription: dead letters for a year\ntopic: dlq.orders-sink\nconfigs: {retention.ms: \"31536000000\"}\n",
		"0805_delete_declared.yaml":    "kind: topic.delete\ndescription: x\ntopic: orders.v2\n",
		"0806_delete_retired.yaml":     "kind: topic.delete\ndescription: the preview topic, retired\ntopic: orders.preview\n",
		"0807_delete_unknown.yaml":     "kind: topic.delete\ndescription: x\ntopic: prices.json\n",
		"0808_delete_live_dlq.yaml":    "kind: topic.delete\ndescription: x\ntopic: dlq.orders-sink\n",
		"0809_delete_retired_dlq.yaml": "kind: topic.delete\ndescription: the preview consumer's letters\ntopic: dlq.preview-sink\n",
		"0810_compact_orders.yaml":     "kind: topic.config\ndescription: x\ntopic: orders.v2\nconfigs: {cleanup.policy: \"compact,delete\", compression.type: zstd}\n",
	})
	got := findingText(fs)
	for _, want := range []string{
		"0801_returns_retention: error: returns.v1 is owned by returns-team (managed: false, ADR 0008)",
		"0802_unknown_topic: error: prices.v1 is neither declared in topics/topics.yaml nor a registered dead-letter topic",
		`0803_bad_configs: error: retention.ms="ten": want an integer`,
		`0803_bad_configs: error: cleanup.policy="compact,keep": want delete, compact or compact,delete`,
		`0803_bad_configs: error: min.cleanable.dirty.ratio="2": want a number from 0 to 1`,
		"0803_bad_configs: error: a topic's partition count never changes (ADR 0015)",
		"0803_bad_configs: error: colour is not a topic config this ledger sets",
		"0805_delete_declared: error: orders.v2 is still declared in topics/topics.yaml",
		"0807_delete_unknown: error: prices.json is not on the retired list",
		"0808_delete_live_dlq: error: dlq.orders-sink is the dead-letter topic of a live deploy/dlq.yaml entry",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("findings lack %q:\n%s", want, got)
		}
	}
	for _, clean := range []string{"0804_dlq_retention", "0806_delete_retired", "0809_delete_retired_dlq", "0810_compact_orders"} {
		if strings.Contains(got, clean+":") {
			t.Errorf("%s is a good step, but:\n%s", clean, got)
		}
	}
}

func TestLintGroupSteps(t *testing.T) {
	fs := lintSteps(t, lintContext(t), map[string]string{
		"0701_seek_preview.yaml":     "kind: group.seek\ndescription: re-read August\ngroup: orders-preview\ntopics: [orders.v2]\nto_time: \"2026-08-01T00:00:00Z\"\n",
		"0702_seek_unknown.yaml":     "kind: group.seek\ndescription: x\ngroup: nobody\ntopics: [orders.v3]\nto: earliest\n",
		"0703_seek_offsets.yaml":     "kind: group.seek\ndescription: x\ngroup: orders-sink\ntopics: [orders.v2]\nto_offsets: {orders.v2: {0: 10, 6: 4, 2: -1}, payments.v1: {0: 1}}\n",
		"0704_seek_other_topic.yaml": "kind: group.seek\ndescription: x\ngroup: orders-preview\ntopics: [payments.v1]\nto: latest\n",
		"0705_seek_future.yaml":      "kind: group.seek\ndescription: x\ngroup: orders-preview\ntopics: [orders.v2]\nto_time: \"2027-01-01T00:00:00Z\"\n",
		"0706_delete_live.yaml":      "kind: group.delete\ndescription: x\ngroup: returns-sink\n",
		"0707_delete_old.yaml":       "kind: group.delete\ndescription: the old preview group\ngroup: preview-sink\n",
	})
	got := findingText(fs)
	for _, want := range []string{
		"0702_seek_unknown: warning: no service of deploy/services.yaml consumes with group nobody",
		"0702_seek_unknown: error: orders.v3 is not declared",
		"0703_seek_offsets: error: orders.v2 has partitions 0-5, not 6",
		"0703_seek_offsets: error: offset -1 of orders.v2/2 is negative",
		"0703_seek_offsets: error: to_offsets names payments.v1, which is not in topics",
		"0704_seek_other_topic: warning: sy-preview (group orders-preview) does not consume payments.v1",
		"0705_seek_future: warning: to_time 2027-01-01T00:00:00Z is in the future",
		"0706_delete_live: error: group returns-sink is sy-returns's consumer group",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("findings lack %q:\n%s", want, got)
		}
	}
	for _, clean := range []string{"0701_seek_preview", "0707_delete_old"} {
		if strings.Contains(got, clean+":") {
			t.Errorf("%s is a good step, but:\n%s", clean, got)
		}
	}
}

func TestLintRegistryGoAndServiceSteps(t *testing.T) {
	c := lintContext(t)
	c.Ops = func(op string) bool { return op == "rebuild-preview" }
	fs := lintSteps(t, c, map[string]string{
		"0401_full.yaml":          "kind: registry.config\ndescription: orders stay FULL\nsubject: orders.v2-value\ncompatibility: FULL_TRANSITIVE\n",
		"0402_lower.yaml":         "kind: registry.config\ndescription: x\nsubject: payments.v1-value\ncompatibility: BACKWARD\n",
		"0403_theirs.yaml":        "kind: registry.config\ndescription: x\nsubject: returns.v1-value\ncompatibility: FULL\n",
		"0404_case.yaml":          "kind: registry.config\ndescription: x\nsubject: orders.v2-value\ncompatibility: full\n",
		"0405_unknown.yaml":       "kind: registry.config\ndescription: x\nsubject: giftcards.v1-value\ncompatibility: FULL\n",
		"0406_op.yaml":            "kind: go\ndescription: rebuild the preview\nop: rebuild-preview\n",
		"0407_op_name.yaml":       "kind: go\ndescription: x\nop: Rebuild_Preview\n",
		"0408_op_unknown.yaml":    "kind: go\ndescription: x\nop: rebuild-everything\n",
		"0409_pause.yaml":         "kind: service.pause\ndescription: hold the preview consumer\nservice: sy-preview\n",
		"0410_pause_forever.yaml": "kind: service.pause\ndescription: TODO\nservice: sy-returns\n",
		"0411_resume.yaml":        "kind: service.resume\ndescription: the preview consumer runs again\nservice: sy-preview\n",
		"0412_unknown.yaml":       "kind: service.resume\ndescription: x\nservice: sy-nothing\n",
		"0414_gap.yaml":           "kind: service.resume\ndescription: the returns consumer runs again\nservice: sy-returns\n",
	})
	got := findingText(fs)
	for _, want := range []string{
		"0402_lower: error: payments.v1-value is an owned subject: it stays FULL (ADR 0001)",
		"0403_theirs: error: returns.v1-value is the subject of returns.v1, owned by returns-team",
		`0404_case: error: compatibility "full" is not one of the registry's levels`,
		"0405_unknown: warning: giftcards.v1-value is not an owned subject",
		`0407_op_name: error: operation "Rebuild_Preview" is not a kebab-case name`,
		"0408_op_unknown: error: operation rebuild-everything is not registered in internal/ops",
		`0410_pause_forever: warning: the description "TODO" says nothing`,
		"0412_unknown: error: deploy/services.yaml has no service sy-nothing",
		"0414_gap: warning: number 0413 is skipped",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("findings lack %q:\n%s", want, got)
		}
	}
	for _, clean := range []string{"0401_full", "0406_op", "0409_pause", "0411_resume"} {
		if strings.Contains(got, clean+":") {
			t.Errorf("%s is a good step, but:\n%s", clean, got)
		}
	}
	// 0410 pauses sy-returns and 0414 resumes it: no "stays paused" warning.
	if strings.Contains(got, "stays paused") {
		t.Errorf("a pause resumed later in the tree was reported:\n%s", got)
	}
}

func TestLintSQLSteps(t *testing.T) {
	fs := lintSteps(t, lintContext(t), map[string]string{
		"0501_backfill.yaml": "kind: sql\ndescription: names of stores 901-905\nsql: |\n" +
			"  -- CREATE TABLE in a comment is not a statement\n" +
			"  UPDATE stores SET name = 'Store; ' || id WHERE id BETWEEN '901' AND '905';\n" +
			"  INSERT INTO currencies (code) VALUES ('CHF') ON CONFLICT DO NOTHING;\n",
		"0502_ddl.yaml":    "kind: sql\ndescription: x\nsql: \"alter table stores add column region text; create index on stores (region)\"\n",
		"0503_txn.yaml":    "kind: sql\ndescription: x\nsql: \"BEGIN; DELETE FROM refunds WHERE id < 0; COMMIT\"\n",
		"0504_all.yaml":    "kind: sql\ndescription: x\nsql: \"DELETE FROM dead_letters\"\n",
		"0505_path.yaml":   "kind: sql\ndescription: x\nsql: \"SET search_path TO public; UPDATE stores SET name = name WHERE true\"\n",
		"0506_dollar.yaml": "kind: sql\ndescription: a function body is one statement\nsql: |\n  DO $$ BEGIN UPDATE stores SET name = name WHERE id = '901'; END $$;\n",
	})
	got := findingText(fs)
	for _, want := range []string{
		"0502_ddl: error: ALTER TABLE... changes the schema: that is a migration",
		"0502_ddl: error: CREATE INDEX... changes the schema",
		"0503_txn: error: BEGIN: a sql step runs in deploy's own transaction",
		"0503_txn: error: COMMIT: a sql step runs in deploy's own transaction",
		"0504_all: warning: DELETE FROM without WHERE changes every row of the table",
		"0505_path: error: SET SEARCH_PATH...",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("findings lack %q:\n%s", want, got)
		}
	}
	for _, clean := range []string{"0501_backfill", "0506_dollar"} {
		if strings.Contains(got, clean+":") {
			t.Errorf("%s is a good step, but:\n%s", clean, got)
		}
	}
}

func TestStatements(t *testing.T) {
	sql := "UPDATE a SET s = 'x;y' WHERE id = 1; -- c;\n/* d; */ INSERT INTO \"we;ird\" VALUES ('it''s;'); DO $f$ BEGIN PERFORM 1; END $f$;;"
	got := ledger.Statements(sql)
	want := []string{
		"UPDATE a SET s = 'x;y' WHERE id = 1",
		`INSERT INTO "we;ird" VALUES ('it''s;')`,
		"DO $f$ BEGIN PERFORM 1; END $f$",
	}
	if len(got) != len(want) {
		t.Fatalf("Statements = %q", got)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Errorf("statement %d = %q, want %q", i, got[i], want[i])
		}
	}
	if s := ledger.Statements("  ;  -- nothing\n"); len(s) != 0 {
		t.Errorf("only a comment: %q", s)
	}
}

// The repository's own ledger lints without errors against the repository, with the operations
// internal/ops registers checked by internal/ops's own test. This holds at every release.
func TestTheRepositorysLedgerLints(t *testing.T) {
	steps, err := ledger.Load("../..")
	if err != nil {
		t.Fatal(err)
	}
	c, err := ledger.LoadContext("../..")
	if err != nil {
		t.Fatal(err)
	}
	if errs := ledger.Errors(ledger.Lint(steps, c)); len(errs) != 0 {
		t.Errorf("deploy/ops has errors:\n%s", findingText(errs))
	}
}
