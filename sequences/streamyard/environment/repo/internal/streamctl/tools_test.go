package streamctl

// The commands that need no cluster: subcommands added to other files' commands, shell
// completion, schemas diff (against the read-only test registry), doctor's repository checks and
// the small renderers the reports share.

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"streamyard/internal/procs"
)

// Every added subcommand is reached with its own arguments, and the command's own subcommands
// still reach the command (a file that sorts before its command's file would panic at init).
func TestEveryExtensionIsReachable(t *testing.T) {
	if len(extensions) == 0 {
		t.Fatal("no extensions registered")
	}
	for name, subs := range extensions {
		for sub, x := range subs {
			if !strings.Contains(commands[name].summary, x.usage) {
				t.Errorf("help of %s lacks %q", name, x.usage)
			}
			var got []string
			saved := x
			subs[sub] = extension{usage: x.usage, run: func(_ context.Context, _ *cli, args []string) error {
				got = append([]string{"called"}, args...)
				return nil
			}}
			code, _, errOut := scRun(t, name, "--repo", scRepoRoot, sub, "first", "--flag", "v")
			subs[sub] = saved
			if code != 0 || strings.Join(got, " ") != "called --repo "+scRepoRoot+" first --flag v" {
				t.Errorf("%s %s: exit %d (%s), extension got %v", name, sub, code, errOut, got)
			}
		}
	}
	code, _, errOut := scRun(t, "topics")
	if code != 2 || errOut != "streamctl topics: usage: streamctl topics list | describe TOPIC\n" {
		t.Errorf("a command's own errors: %d %q", code, errOut)
	}
}

func TestSubcommandAt(t *testing.T) {
	for _, tc := range []struct {
		args []string
		want int
	}{
		{nil, -1},
		{[]string{"diff", "a"}, 0},
		{[]string{"--repo", "/r", "report"}, 2},
		{[]string{"-repo", "/r", "--json", "report"}, 3},
		{[]string{"--json"}, -1},
	} {
		if got := subcommandAt(tc.args); got != tc.want {
			t.Errorf("%v: %d, want %d", tc.args, got, tc.want)
		}
	}
}

func TestEveryCommandCompletes(t *testing.T) {
	for name := range commands {
		if _, ok := completions[name]; !ok {
			t.Errorf("command %s has no entry in completions", name)
		}
	}
	for name := range completions {
		if _, ok := commands[name]; !ok {
			t.Errorf("completions has %s, which is not a command", name)
		}
	}
	for name, subs := range extensions {
		for sub := range subs {
			found := false
			for _, s := range completions[name].subs {
				found = found || s == sub
			}
			if !found {
				t.Errorf("completions of %s lack %s", name, sub)
			}
		}
	}
}

func TestCompletionScript(t *testing.T) {
	code, out, _ := scRun(t, "completion", "bash")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	words := map[string]bool{}
	for _, l := range scLines(out) {
		if v, ok := strings.CutPrefix(l, "_streamctl_topics='"); ok {
			for _, w := range strings.Fields(strings.TrimSuffix(v, "'")) {
				words[w] = true
			}
		}
	}
	for _, w := range []string{"orders.v2", "payments.v1", "refunds.v1", "dlq.orders-sink", "dlq.payments-sink"} {
		if !words[w] {
			t.Errorf("topics to complete lack %s: %v", w, words)
		}
	}
	for _, want := range []string{
		"_streamctl_specs='orders payments refunds",
		"_streamctl_components='schemas topics migrate seed ops build'",
		"    lag)\n",
		"            --topic) COMPREPLY=($(compgen -W \"$_streamctl_topics\" -- \"$cur\")); return ;;\n",
		"complete -F _streamctl bin/streamctl\n",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("script lacks %q", want)
		}
	}
	if !strings.Contains(out, "_streamctl_subjects='") || !strings.Contains(out, "payments.v1-value") {
		t.Error("subjects missing")
	}
	code, zsh, _ := scRun(t, "completion", "zsh")
	if code != 0 || !strings.HasPrefix(zsh, "# zsh: completion through bash's (bashcompinit).\n") || !strings.HasSuffix(zsh, out) {
		t.Errorf("zsh: exit %d", code)
	}
	if code, _, errOut := scRun(t, "completion", "fish"); code != 2 || !strings.Contains(errOut, "usage: streamctl completion bash|zsh") {
		t.Errorf("fish: %d %q", code, errOut)
	}
}

// xPayments registers the repository's four payments.v1-value versions under ids 501-504.
func xPayments(t *testing.T) *scRegistry {
	t.Helper()
	reg := newSCEnv(t, nil).reg
	for v := 1; v <= 4; v++ {
		reg.registerFile(t, "payments.v1-value", v, 500+v)
	}
	reg.levels["payments.v1-value"] = "FULL"
	return reg
}

func TestSchemasDiffHistory(t *testing.T) {
	xPayments(t)
	code, out, errOut := scRun(t, "schemas", "diff", "payments.v1-value")
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	for _, want := range []string{
		"subject payments.v1-value: 4 version(s), compatibility FULL\n",
		"--- payments.v1-value v1 (id 501)\n+++ payments.v1-value v2 (id 502)\nrecord sy.payments.Payment\n  + field psp_reference: [null, string], default null\n",
		"--- payments.v1-value v3 (id 503)\n+++ payments.v1-value v4 (id 504)\nrecord sy.payments.Payment\n  + field three_ds: boolean, default false, doc \"Whether the payment went through 3-D Secure.\"\n",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	if strings.Count(out, "(backward): yes\n") != 3 || strings.Count(out, "(forward):  yes\n") != 3 {
		t.Errorf("every step of a FULL subject resolves both ways:\n%s", out)
	}
}

func TestSchemasDiffTwoSides(t *testing.T) {
	xPayments(t)
	code, out, _ := scRun(t, "schemas", "diff", "payments.v1-value@4", "id:501")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	if !strings.HasPrefix(out, "--- payments.v1-value v4 (id 504)\n+++ id 501 (payments.v1-value v1)\n") {
		t.Errorf("labels:\n%s", out)
	}
	for _, f := range []string{"psp_reference", "card_scheme", "three_ds"} {
		if !strings.Contains(out, "  - field "+f+": ") {
			t.Errorf("%s not removed:\n%s", f, out)
		}
	}

	// A draft that adds a required field and a symbol, and renames a field with an alias.
	var doc map[string]any
	if err := json.Unmarshal([]byte(scSchemaFile(t, "payments.v1-value", 4)), &doc); err != nil {
		t.Fatal(err)
	}
	fields := doc["fields"].([]any)
	for _, f := range fields {
		m := f.(map[string]any)
		switch m["name"] {
		case "method":
			enum := m["type"].(map[string]any)
			enum["symbols"] = append(enum["symbols"].([]any), "GIFT_CARD")
		case "card_scheme":
			m["name"], m["aliases"] = "card_network", []string{"card_scheme"}
		}
	}
	doc["fields"] = append(fields, map[string]any{"name": "terminal_id", "type": "string"})
	draft, _ := json.Marshal(doc)
	path := filepath.Join(t.TempDir(), "v5.avsc")
	if err := os.WriteFile(path, draft, 0o644); err != nil {
		t.Fatal(err)
	}
	code, out, _ = scRun(t, "schemas", "diff", "payments.v1-value", path)
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	for _, want := range []string{
		"+++ " + path + "\n",
		"  ~ field card_scheme renamed card_network (alias)\n",
		"  + field terminal_id: string, no default\n",
		"enum sy.payments.PaymentMethod\n  + symbol GIFT_CARD\n",
		"the new reads data written with the old (backward): no: ",
		"the old reads data written with the new (forward):  no: ",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
}

func TestSchemasDiffRefusals(t *testing.T) {
	xPayments(t)
	for _, tc := range []struct {
		args []string
		code int
		want string
	}{
		{[]string{"schemas", "diff"}, 2, "streamctl schemas: usage: streamctl schemas diff SUBJECT | diff FROM TO"},
		{[]string{"schemas", "diff", "payments.v1-value@2"}, 2, "streamctl schemas: schemas diff with one argument takes a subject"},
		{[]string{"schemas", "diff", "payments.v1-value@two", "payments.v1-value"}, 2, "streamctl schemas: a version is a number"},
		{[]string{"schemas", "diff", "loyalty-value"}, 1, "schemas diff: no subject loyalty-value in the registry"},
		{[]string{"schemas", "diff", "payments.v1-value@9", "payments.v1-value"}, 1, "schemas diff: payments.v1-value version 9: "},
	} {
		code, _, errOut := scRun(t, tc.args...)
		if code != tc.code || !strings.HasPrefix(errOut, tc.want) {
			t.Errorf("%v: exit %d %q, want %d %q", tc.args, code, errOut, tc.code, tc.want)
		}
	}
}

// In a sandbox a subject registered under the namespace is the one compared.
func TestSchemasDiffInANamespace(t *testing.T) {
	reg := xPayments(t)
	reg.register("sbx2.payments.v1-value", 601, scSchemaFile(t, "payments.v1-value", 1))
	reg.register("sbx2.payments.v1-value", 602, scSchemaFile(t, "payments.v1-value", 2))
	t.Setenv("SY_NAMESPACE", "sbx2")
	code, out, _ := scRun(t, "schemas", "diff", "payments.v1-value")
	if code != 0 || !strings.HasPrefix(out, "subject sbx2.payments.v1-value: 2 version(s)") {
		t.Fatalf("exit %d:\n%s", code, out)
	}
}

func TestDoctorRepository(t *testing.T) {
	code, out, errOut := scRun(t, "doctor", "--only", "repo")
	if code != 0 {
		t.Fatalf("exit %d: %s\n%s", code, errOut, out)
	}
	for _, want := range []string{"ok   repository ", "ok   topics.yaml ", "ok   services.yaml ", "ok   dlq.yaml ",
		"ok   migrations         ", "ok   registry.lock "} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	if !strings.HasSuffix(out, " 0 failure(s)\n") {
		t.Errorf("summary:\n%s", out)
	}
	if code, _, errOut := scRun(t, "doctor", "--only", "repo,network"); code != 2 || !strings.Contains(errOut, `unknown area "network"`) {
		t.Errorf("unknown area: %d %q", code, errOut)
	}
}

// A tree whose sum and lock disagree with its files fails, and says what to run.
func TestDoctorFindsADriftedTree(t *testing.T) {
	root := t.TempDir()
	files := map[string]string{
		"go.mod":                    "module streamyard\n\ngo 1.26\n",
		"topics/topics.yaml":        "topics:\n  - name: tickets.v1\n    partitions: 2\n",
		"deploy/services.yaml":      "services:\n  - name: sy-tickets\n    cmd: sy-tickets\n    group: tickets-sink\n    topics: [tickets.v1]\n    dlq: true\n",
		"deploy/dlq.yaml":           "topics: []\n",
		"db/migrations/0001_a.sql":  "CREATE TABLE a (id int);\n",
		"db/migrations.sum":         "0001_a.sql 00\n",
		"schemas/registry.lock":     "",
		"cmd/sy-tickets/main.go":    "package main\n",
		"build/sy-tickets":          "",
		"internal/tickets/sink.go":  "package tickets\n",
		"deploy/ops/.keep":          "",
		"schemas/consumers/.keep":   "",
		"internal/tickets/doc.yaml": "x: 1\n",
	}
	for name, body := range files {
		p := filepath.Join(root, name)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	old := time.Now().Add(-time.Hour)
	if err := os.Chtimes(filepath.Join(root, "build/sy-tickets"), old, old); err != nil {
		t.Fatal(err)
	}
	var out, errOut strings.Builder
	code := Run([]string{"--repo", root, "doctor", "--only", "repo"}, &out, &errOut)
	if code != 1 {
		t.Fatalf("exit %d:\n%s", code, out.String())
	}
	for _, want := range []string{
		"FAIL dlq.yaml           groups that dead-letter but are not registered: tickets-sink (ADR 0003)\n",
		"FAIL migrations         db/migrations.sum does not match the files (0001_a.sql) (streamctl db sum)\n",
		"WARN build              older than ",
		": sy-tickets (streamctl deploy --component build)\n",
	} {
		if !strings.Contains(out.String(), want) {
			t.Errorf("output lacks %q:\n%s", want, out.String())
		}
	}
}

// streamctl up writes the files procs reads back; both must agree on where they are.
func TestRunDirectoryLayoutIsShared(t *testing.T) {
	if runDir("/r") != procs.RunDir("/r") || logDir("/r") != procs.LogDir("/r") {
		t.Fatalf("streamctl uses %s and %s, procs %s and %s", runDir("/r"), logDir("/r"), procs.RunDir("/r"), procs.LogDir("/r"))
	}
}

func TestRenderers(t *testing.T) {
	for d, want := range map[time.Duration]string{
		0: "0s", 45 * time.Second: "45s", 12*time.Minute + 30*time.Second: "12m30s", 3*time.Hour + 5*time.Minute: "3h05m",
		52 * time.Hour: "2d04h", -90 * time.Second: "-1m30s",
	} {
		if got := shortDuration(d); got != want {
			t.Errorf("shortDuration(%s) = %s, want %s", d, got, want)
		}
	}
	for n, want := range map[int64]string{812: "812 B", 3482: "3.4 KiB", 1 << 30: "1.0 GiB"} {
		if got := sizeText(n); got != want {
			t.Errorf("sizeText(%d) = %s, want %s", n, got, want)
		}
	}
	for ms, want := range map[string]string{"-1": "never", "604800000": "7d", "7200000": "2h", "90000": "1m30s", "x": "x"} {
		if got := msText(ms); got != want {
			t.Errorf("msText(%s) = %s, want %s", ms, got, want)
		}
	}
	for msg, want := range map[string]string{
		`invalid order: unknown store "919"`:                "invalid order: unknown store \"…\"",
		"decode (writer schema id 504): body: short buffer": "decode (writer schema id N): body: short buffer",
		"window 2026-06-09T12:00:00Z closed":                "window N:N:N closed",
		"":                                                  "-",
	} {
		if got := errorShape(msg); got != want {
			t.Errorf("errorShape(%q) = %q, want %q", msg, got, want)
		}
	}
}
