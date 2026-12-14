package ledger_test

import (
	"bytes"
	"errors"
	"strings"
	"testing"
	"time"

	"streamyard/pkg/ledger"
)

// A deploy's plan: pre-phase steps, then migrations, then the rest, as ADR 0005 orders them.

func releaseSteps(t *testing.T) []ledger.Step {
	t.Helper()
	steps, err := ledger.Load(release)
	if err != nil {
		t.Fatal(err)
	}
	return steps
}

func TestNewPlanOrdersPhasesAroundTheMigrations(t *testing.T) {
	steps := releaseSteps(t)
	applied := []ledger.Applied{{Number: 100, Name: "0100_previous_release", AppliedAt: time.Date(2026, 8, 30, 9, 0, 0, 0, time.UTC)}}
	p, err := ledger.NewPlan(steps, applied, []string{"0031_preview_rebuild.sql"})
	if err != nil {
		t.Fatal(err)
	}
	if len(p.Pre) != 1 || p.Pre[0].Name != "0101_pause_preview_consumer" || len(p.Post) != 5 || p.Highest != "0100_previous_release" || p.Applied != 1 {
		t.Fatalf("plan %+v", p)
	}
	var b bytes.Buffer
	if err := p.WriteText(&b); err != nil {
		t.Fatal(err)
	}
	text := b.String()
	for _, want := range []string{
		"deploy plan: 1 pre-phase step, 1 migration, 5 steps (after 0100_previous_release, 1 step applied)",
		"pre   0101_pause_preview_consumer",
		"db    0031_preview_rebuild.sql",
		"post  0102_seek_preview_group",
		"move group orders-preview on orders.v2 to the first offsets at or after 2026-09-01T00:00:00Z",
		"set retention.ms=34560000000 on topic payments.v1",
		"run SQL: UPDATE stores SET name = 'Store ' || id WHERE id BETWEEN ...",
		"run operation rebuild-preview --from 2026-08-01 --to 2026-09-01",
		"resume sy-preview",
	} {
		if !strings.Contains(text, want) {
			t.Errorf("plan lacks %q:\n%s", want, text)
		}
	}
	if strings.Index(text, "pre   0101") > strings.Index(text, "db    0031") || strings.Index(text, "db    0031") > strings.Index(text, "post  0102") {
		t.Errorf("not in deploy order:\n%s", text)
	}
}

func TestNewPlanPassesPendingsRefusal(t *testing.T) {
	steps := releaseSteps(t)
	applied := []ledger.Applied{{Number: 104, Name: "0104_other_step"}}
	_, err := ledger.NewPlan(steps, applied, nil)
	var re *ledger.RefusalError
	if !errors.As(err, &re) {
		t.Fatalf("NewPlan over a ledger Pending refuses: %v", err)
	}
}

func TestAnEmptyPlanSaysSo(t *testing.T) {
	steps := releaseSteps(t)
	var applied []ledger.Applied
	for _, s := range steps {
		applied = append(applied, ledger.Applied{Number: s.Number, Name: s.Name, Checksum: s.Checksum})
	}
	p, err := ledger.NewPlan(steps, applied, nil)
	if err != nil {
		t.Fatal(err)
	}
	if !p.Empty() {
		t.Fatalf("every step applied, plan %+v", p)
	}
	var b bytes.Buffer
	_ = p.WriteText(&b)
	if !strings.Contains(b.String(), "0 pre-phase steps, 0 migrations, 0 steps") || !strings.Contains(b.String(), "nothing to run") {
		t.Errorf("empty plan:\n%s", b.String())
	}
}

func TestSummaryOfEachKind(t *testing.T) {
	cases := map[string]ledger.Step{
		"delete topic orders.preview":                               {Kind: "topic.delete", Topic: "orders.preview"},
		"delete group preview-sink":                                 {Kind: "group.delete", Group: "preview-sink"},
		"set subject orders.v2-value to FULL":                       {Kind: "registry.config", Subject: "orders.v2-value", Compat: "FULL"},
		"move group orders-sink on orders.v2 to the latest offsets": {Kind: "group.seek", Group: "orders-sink", Topics: []string{"orders.v2"}, To: "latest"},
		"move group orders-sink on orders.v2 to given offsets (3 partitions)": {Kind: "group.seek", Group: "orders-sink", Topics: []string{"orders.v2"},
			ToOffsets: map[string]map[int32]int64{"orders.v2": {0: 1, 1: 2, 2: 3}}},
		"run operation reindex":                         {Kind: "go", Op: "reindex"},
		"run SQL: SELECT 1 (+1 more statements)":        {Kind: "sql", SQL: "SELECT 1; SELECT 2;"},
		"pause sy-api (streamctl up will not start it)": {Kind: "service.pause", Service: "sy-api"},
	}
	for want, s := range cases {
		if got := ledger.Summary(s); got != want {
			t.Errorf("Summary(%s) = %q, want %q", s.Kind, got, want)
		}
	}
}
