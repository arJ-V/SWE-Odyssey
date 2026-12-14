package ledger_test

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"streamyard/pkg/ledger"
)

// The ops ledger (ADR 0005): numbered steps in deploy/ops, each of one kind, checked when loaded;
// Pending decides what a deploy runs and refuses a ledger that disagrees with ops_applied.
// testdata/release is a release's ledger with one step of each common kind.

const release = "testdata/release"

// repoWith writes one step file into a fresh repository and returns its root.
func repoWith(t *testing.T, files map[string]string) string {
	t.Helper()
	root := t.TempDir()
	dir := filepath.Join(root, ledger.Dir)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	for name, body := range files {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

func TestLoadReadsAReleaseInNumberOrder(t *testing.T) {
	steps, err := ledger.Load(release)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, s := range steps {
		names = append(names, s.Name)
	}
	want := "0101_pause_preview_consumer 0102_seek_preview_group 0103_payments_retention 0104_backfill_store_names 0105_rebuild_preview 0106_resume_preview_consumer"
	if strings.Join(names, " ") != want {
		t.Fatalf("steps %v, want %s (README and .keep are not steps)", names, want)
	}
	for i, s := range steps {
		if s.Number != 101+i {
			t.Errorf("%s: number %d", s.Name, s.Number)
		}
		if s.Path != filepath.Join(ledger.Dir, s.Name+".yaml") {
			t.Errorf("%s: path %s", s.Name, s.Path)
		}
		data, err := os.ReadFile(filepath.Join(release, s.Path))
		if err != nil {
			t.Fatal(err)
		}
		sum := sha256.Sum256(data)
		if s.Checksum != hex.EncodeToString(sum[:]) {
			t.Errorf("%s: checksum %s is not the sha256 of the file", s.Name, s.Checksum)
		}
	}
}

func TestLoadParsesEachKindsFields(t *testing.T) {
	steps, err := ledger.Load(release)
	if err != nil {
		t.Fatal(err)
	}
	by := map[string]ledger.Step{}
	for _, s := range steps {
		by[s.Kind] = s
	}
	if s := by["service.pause"]; s.Service != "sy-preview" || !s.IsPre() || s.PhaseName() != "pre" {
		t.Errorf("service.pause: %+v", s)
	}
	seek := by["group.seek"]
	if seek.Group != "orders-preview" || len(seek.Topics) != 1 || seek.Topics[0] != "orders.v2" {
		t.Errorf("group.seek: %+v", seek)
	}
	at, err := seek.SeekTime()
	if err != nil || !at.Equal(time.Date(2026, 9, 1, 0, 0, 0, 0, time.UTC)) {
		t.Errorf("group.seek time %v, %v", at, err)
	}
	if seek.IsPre() || seek.PhaseName() != "post" {
		t.Errorf("a step without a phase runs after migrations; got %q", seek.PhaseName())
	}
	if s := by["topic.config"]; s.Topic != "payments.v1" || s.Configs["retention.ms"] != "34560000000" {
		t.Errorf("topic.config: %+v", s)
	}
	if s := by["sql"]; !strings.Contains(s.SQL, "UPDATE stores") {
		t.Errorf("sql: %q", s.SQL)
	}
	if s := by["go"]; s.Op != "rebuild-preview" || strings.Join(s.Args, " ") != "--from 2026-08-01 --to 2026-09-01" {
		t.Errorf("go: %+v", s)
	}
	if s := by["service.resume"]; s.Service != "sy-preview" {
		t.Errorf("service.resume: %+v", s)
	}
	if !strings.HasPrefix(by["service.pause"].Description, "Stop the preview consumer") {
		t.Errorf("folded description %q", by["service.pause"].Description)
	}
}

func TestLoadWithoutALedgerDirectory(t *testing.T) {
	steps, err := ledger.Load(t.TempDir())
	if err != nil || steps != nil {
		t.Fatalf("Load of a tree without deploy/ops = %v, %v; want nothing and no error", steps, err)
	}
}

func TestLoadOfAnEmptyLedger(t *testing.T) {
	steps, err := ledger.Load(repoWith(t, map[string]string{".keep": ""}))
	if err != nil || len(steps) != 0 {
		t.Fatalf("Load of an empty ledger = %v, %v", steps, err)
	}
}

func TestLoadRefusesBadFileNames(t *testing.T) {
	for _, name := range []string{
		"42_short_number.yaml",
		"00042_long_number.yaml",
		"0042-dash.yaml",
		"0042_Upper.yaml",
		"0042_spaces here.yaml",
		"0042_name.yml",
		"0042.yaml",
		"notes.txt",
	} {
		root := repoWith(t, map[string]string{name: "kind: sql\ndescription: x\nsql: SELECT 1\n"})
		_, err := ledger.Load(root)
		if err == nil || !strings.Contains(err.Error(), "NNNN_<name>.yaml") {
			t.Errorf("Load with %q = %v, want the naming refusal", name, err)
		}
	}
}

func TestLoadSkipsDirectoriesAndReadmes(t *testing.T) {
	root := repoWith(t, map[string]string{
		"README.md":            "notes",
		"README":               "notes",
		"0001_first_step.yaml": "kind: sql\ndescription: x\nsql: SELECT 1\n",
	})
	if err := os.Mkdir(filepath.Join(root, ledger.Dir, "archive"), 0o755); err != nil {
		t.Fatal(err)
	}
	steps, err := ledger.Load(root)
	if err != nil || len(steps) != 1 {
		t.Fatalf("Load = %v, %v; want the one step", steps, err)
	}
}

func TestLoadRefusesTwoStepsWithOneNumber(t *testing.T) {
	root := repoWith(t, map[string]string{
		"0107_one.yaml": "kind: sql\ndescription: x\nsql: SELECT 1\n",
		"0107_two.yaml": "kind: sql\ndescription: y\nsql: SELECT 2\n",
	})
	_, err := ledger.Load(root)
	if err == nil || !strings.Contains(err.Error(), "same number") {
		t.Fatalf("Load = %v, want the duplicate-number refusal", err)
	}
}

func TestLoadRefusesUnknownFields(t *testing.T) {
	root := repoWith(t, map[string]string{"0107_typo.yaml": "kind: topic.config\ndescription: x\ntopic: payments.v1\nconfig:\n  retention.ms: \"1\"\n"})
	_, err := ledger.Load(root)
	if err == nil || !strings.Contains(err.Error(), "config") {
		t.Fatalf("Load with a misspelt field = %v, want a refusal naming it", err)
	}
}

func TestLoadChecksEachKind(t *testing.T) {
	cases := []struct {
		name, body, want string
	}{
		{"unknown kind", "kind: topic.create\ndescription: x\ntopic: a\n", `unknown kind "topic.create"`},
		{"no kind", "description: x\n", `unknown kind ""`},
		{"bad phase", "kind: sql\nphase: during\ndescription: x\nsql: SELECT 1\n", "phase must be pre or post"},
		{"no description", "kind: sql\nsql: SELECT 1\n", "needs a description"},
		{"blank description", "kind: sql\ndescription: \"  \"\nsql: SELECT 1\n", "needs a description"},
		{"topic.config without configs", "kind: topic.config\ndescription: x\ntopic: a\n", "needs topic and configs"},
		{"topic.config without topic", "kind: topic.config\ndescription: x\nconfigs: {retention.ms: \"1\"}\n", "needs topic and configs"},
		{"topic.delete without topic", "kind: topic.delete\ndescription: x\n", "needs topic"},
		{"group.seek without topics", "kind: group.seek\ndescription: x\ngroup: g\nto: earliest\n", "needs group and topics"},
		{"group.seek without group", "kind: group.seek\ndescription: x\ntopics: [a]\nto: earliest\n", "needs group and topics"},
		{"group.seek without a target", "kind: group.seek\ndescription: x\ngroup: g\ntopics: [a]\n", "exactly one of"},
		{"group.seek with two targets", "kind: group.seek\ndescription: x\ngroup: g\ntopics: [a]\nto: latest\nto_time: \"2026-09-01T00:00:00Z\"\n", "exactly one of"},
		{"group.seek to a bad time", "kind: group.seek\ndescription: x\ngroup: g\ntopics: [a]\nto_time: \"2026-09-01 00:00\"\n", "to_time"},
		{"group.seek to a bad end", "kind: group.seek\ndescription: x\ngroup: g\ntopics: [a]\nto: middle\n", "earliest or latest"},
		{"group.delete without group", "kind: group.delete\ndescription: x\n", "needs group"},
		{"registry.config without level", "kind: registry.config\ndescription: x\nsubject: a-value\n", "needs subject and compatibility"},
		{"sql without sql", "kind: sql\ndescription: x\nsql: \"  \"\n", "needs sql"},
		{"go without op", "kind: go\ndescription: x\nargs: [a]\n", "needs op"},
		{"service.pause without service", "kind: service.pause\ndescription: x\n", "needs service"},
		{"service.resume without service", "kind: service.resume\ndescription: x\n", "needs service"},
	}
	for _, c := range cases {
		root := repoWith(t, map[string]string{"0107_step.yaml": c.body})
		_, err := ledger.Load(root)
		if err == nil || !strings.Contains(err.Error(), c.want) {
			t.Errorf("%s: Load = %v, want an error containing %q", c.name, err, c.want)
			continue
		}
		if !strings.HasPrefix(err.Error(), filepath.Join(ledger.Dir, "0107_step.yaml")) {
			t.Errorf("%s: error %q does not start with the step's path", c.name, err)
		}
	}
}

func TestLoadAcceptsEveryKind(t *testing.T) {
	bodies := map[string]string{
		"topic.config":    "topic: a\nconfigs: {retention.ms: \"1\"}\n",
		"topic.delete":    "topic: a\n",
		"group.seek":      "group: g\ntopics: [a]\nto_offsets:\n  a:\n    0: 10\n    1: 12\n",
		"group.delete":    "group: g\n",
		"registry.config": "subject: a-value\ncompatibility: FULL\n",
		"sql":             "sql: SELECT 1\n",
		"go":              "op: something\n",
		"service.pause":   "service: sy-a\n",
		"service.resume":  "service: sy-a\n",
	}
	if len(bodies) != len(ledger.Kinds) {
		t.Fatalf("%d kinds tested, ledger.Kinds has %d", len(bodies), len(ledger.Kinds))
	}
	for kind, rest := range bodies {
		if !ledger.Kinds[kind] {
			t.Errorf("%s is not in ledger.Kinds", kind)
		}
		root := repoWith(t, map[string]string{"0107_step.yaml": "kind: " + kind + "\ndescription: x\n" + rest})
		steps, err := ledger.Load(root)
		if err != nil || len(steps) != 1 {
			t.Errorf("%s: Load = %v, %v", kind, steps, err)
			continue
		}
		if kind == "group.seek" && steps[0].ToOffsets["a"][1] != 12 {
			t.Errorf("to_offsets parsed as %v", steps[0].ToOffsets)
		}
	}
}

func applied(steps []ledger.Step) []ledger.Applied {
	var out []ledger.Applied
	for _, s := range steps {
		out = append(out, ledger.Applied{Number: s.Number, Name: s.Name, Kind: s.Kind, Phase: s.PhaseName(),
			Description: s.Description, Checksum: s.Checksum, AppliedAt: time.Date(2026, 9, 20, 6, 0, 0, 0, time.UTC)})
	}
	return out
}

func TestPendingRunsWhatIsAboveTheHighestApplied(t *testing.T) {
	steps, err := ledger.Load(release)
	if err != nil {
		t.Fatal(err)
	}
	// Production applied up to 0100 (pruned from the tree since) and this release's first two.
	done := append([]ledger.Applied{{Number: 100, Name: "0100_older_release"}}, applied(steps[:2])...)
	pending, err := ledger.Pending(steps, done)
	if err != nil {
		t.Fatal(err)
	}
	if len(pending) != 4 || pending[0].Number != 103 || pending[3].Number != 106 {
		t.Fatalf("pending %v, want 0103..0106", names(pending))
	}
	// Nothing applied: everything is pending.
	if pending, err := ledger.Pending(steps, nil); err != nil || len(pending) != 6 {
		t.Fatalf("Pending with nothing applied = %v, %v", names(pending), err)
	}
	// Everything applied: nothing is.
	if pending, err := ledger.Pending(steps, applied(steps)); err != nil || len(pending) != 0 {
		t.Fatalf("Pending with all applied = %v, %v", names(pending), err)
	}
}

func names(steps []ledger.Step) []string {
	var out []string
	for _, s := range steps {
		out = append(out, s.Name)
	}
	return out
}

func refusal(t *testing.T, err error, want string) {
	t.Helper()
	var re *ledger.RefusalError
	if !errors.As(err, &re) {
		t.Fatalf("Pending = %v, want a RefusalError", err)
	}
	if !strings.Contains(re.Msg, want) {
		t.Fatalf("refusal %q, want it to contain %q", re.Msg, want)
	}
}

func TestPendingRefusesANumberAlreadyTaken(t *testing.T) {
	steps, _ := ledger.Load(release)
	done := []ledger.Applied{{Number: 101, Name: "0101_something_else", Checksum: "abc"}}
	_, err := ledger.Pending(steps, done)
	refusal(t, err, "number 0101 already used by applied step 0101_something_else")
}

func TestPendingRefusesAnEditedAppliedStep(t *testing.T) {
	steps, _ := ledger.Load(release)
	done := applied(steps[:1])
	done[0].Checksum = strings.Repeat("0", 64)
	_, err := ledger.Pending(steps, done)
	refusal(t, err, "was applied on 2026-09-20 and its file has changed")
}

func TestPendingIgnoresAMissingChecksum(t *testing.T) {
	steps, _ := ledger.Load(release)
	done := applied(steps[:1])
	done[0].Checksum = "" // rows recorded before checksums were kept
	pending, err := ledger.Pending(steps, done)
	if err != nil || len(pending) != 5 {
		t.Fatalf("Pending = %v, %v", names(pending), err)
	}
}

func TestPendingRefusesANumberAtOrBelowTheHighestApplied(t *testing.T) {
	steps, _ := ledger.Load(release)
	done := []ledger.Applied{{Number: 104, Name: "0104_from_another_branch"}}
	_, err := ledger.Pending(steps[:3], done)
	refusal(t, err, "number 0101 is at or below the highest applied step 0104_from_another_branch")
}

func TestFilterSplitsPhases(t *testing.T) {
	steps, _ := ledger.Load(release)
	pre := ledger.Filter(steps, true)
	post := ledger.Filter(steps, false)
	if len(pre) != 1 || pre[0].Kind != "service.pause" {
		t.Errorf("pre %v", names(pre))
	}
	if len(post) != 5 || post[0].Number != 102 {
		t.Errorf("post %v", names(post))
	}
	if ledger.Filter(nil, true) != nil {
		t.Error("Filter(nil) is not nil")
	}
}

// The repository's own ledger loads: every step in deploy/ops is well formed.
func TestTheRepositorysLedgerLoads(t *testing.T) {
	steps, err := ledger.Load(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	for i := 1; i < len(steps); i++ {
		if steps[i].Number <= steps[i-1].Number {
			t.Errorf("%s after %s", steps[i].Name, steps[i-1].Name)
		}
	}
}
