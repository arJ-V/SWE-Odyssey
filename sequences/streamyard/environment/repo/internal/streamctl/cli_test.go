package streamctl

// The command line itself: help, exit codes (0 done, 1 failed, 2 used wrongly), --repo, and flags
// after positional arguments. Runbooks and graders call streamctl from scripts and rely on these.

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
)

func TestHelpListsEveryCommandInOrder(t *testing.T) {
	code, out, _ := scRun(t, "help")
	if code != 0 {
		t.Fatalf("help exited %d", code)
	}
	lines := scLines(out)
	if len(lines) < 3 || !strings.HasPrefix(lines[0], "streamctl: ") || !strings.Contains(lines[len(lines)-1], "docs/runbooks/") {
		t.Fatalf("help:\n%s", out)
	}
	var listed []string
	for _, l := range lines[1 : len(lines)-1] {
		f := strings.Fields(l)
		if len(f) < 2 {
			t.Errorf("%q has no summary", l)
			continue
		}
		listed = append(listed, f[0])
	}
	if !sort.StringsAreSorted(listed) {
		t.Errorf("not sorted: %v", listed)
	}
	if len(listed) != len(commands) {
		t.Errorf("help lists %d commands, %d are registered", len(listed), len(commands))
	}
	// The commands the runbooks name.
	for _, name := range []string{"deploy", "verify", "gen", "check-schemas", "db", "inspect", "inspect-dlq", "dlq", "replay",
		"verify-sink", "sandbox", "ops", "produce", "schemas", "topics", "groups", "up", "down", "status", "stores",
		"warehouses", "finance", "dev"} {
		if _, ok := commands[name]; !ok {
			t.Errorf("no command %s", name)
		}
	}
	for _, h := range []string{"-h", "--help"} {
		if code, out2, _ := scRun(t, h); code != 0 || out2 != out {
			t.Errorf("%s: exit %d", h, code)
		}
	}
}

func TestWithoutACommandHelpIsAUsageError(t *testing.T) {
	var out, errOut bytes.Buffer
	if code := Run(nil, &out, &errOut); code != 2 || !strings.HasPrefix(out.String(), "streamctl: ") {
		t.Fatalf("exit %d, output %q", code, out.String())
	}
}

func TestAnUnknownCommand(t *testing.T) {
	code, out, errOut := scRun(t, "deplyo", "--all")
	if code != 2 || out != "" || errOut != "streamctl: unknown command \"deplyo\" (streamctl help)\n" {
		t.Fatalf("exit %d, stdout %q, stderr %q", code, out, errOut)
	}
}

// A command used wrongly exits 2 with "streamctl <command>: <usage>" on standard error.
func TestUsageErrorsExit2(t *testing.T) {
	for _, tc := range []struct {
		args []string
		want string
	}{
		{[]string{"deploy"}, "streamctl deploy: give --all or --component NAME (components: schemas, topics, migrate, seed, ops, build)"},
		{[]string{"inspect"}, "streamctl inspect: usage: streamctl inspect <topic> [flags]"},
		{[]string{"inspect", "orders.v2", "--count", "many"}, "streamctl inspect: invalid value \"many\" for flag -count"},
		{[]string{"inspect-dlq"}, "streamctl inspect-dlq: usage: streamctl inspect-dlq GROUP [--reason R]"},
		{[]string{"dlq", "replay", "orders-sink"}, "streamctl dlq: usage: streamctl dlq redrive GROUP [--reason R] [--dry-run]"},
		{[]string{"replay", "--group", "orders-sink"}, "streamctl replay: usage: streamctl replay --group G --from TIME|OFFSET|earliest [--topic T]"},
		{[]string{"sandbox"}, "streamctl sandbox: usage: streamctl sandbox create | drop N | list"},
		{[]string{"sandbox", "drop", "first"}, "streamctl sandbox: a sandbox is a number (sbx1 is 1)"},
		{[]string{"sandbox", "rename"}, "streamctl sandbox: unknown sandbox command \"rename\""},
		{[]string{"ops", "apply"}, "streamctl ops: usage: streamctl ops list"},
		{[]string{"db", "migrate"}, "streamctl db: usage: streamctl db sum"},
		{[]string{"produce", "orders.v2", "{}"}, "streamctl produce: usage: streamctl produce [--namespace NS] TOPIC --schema-version N JSON|@FILE"},
		{[]string{"finance", "export"}, "streamctl finance: usage: streamctl finance export --day D"},
		{[]string{"finance", "export", "--day", "9 June"}, "streamctl finance: --day: "},
		{[]string{"stores", "show", "207"}, "streamctl stores: usage: streamctl stores list"},
		{[]string{"warehouses"}, "streamctl warehouses: usage: streamctl warehouses list"},
		{[]string{"dev", "reset"}, "streamctl dev: usage: streamctl dev seed"},
		{[]string{"verify-sink"}, "streamctl verify-sink: usage: streamctl verify-sink SPEC (specs: ["},
		{[]string{"verify-sink", "orders", "--from", "yesterday"}, "streamctl verify-sink: parsing time \"yesterday\""},
	} {
		code, out, errOut := scRun(t, tc.args...)
		if code != 2 || !strings.HasPrefix(errOut, tc.want) {
			t.Errorf("%v: exit %d, stderr %q, want 2 and %q", tc.args, code, errOut, tc.want)
		}
		if out != "" {
			t.Errorf("%v: stdout %q", tc.args, out)
		}
	}
}

// --repo is taken off the front of the arguments, and also accepted after the command.
func TestRepoFlag(t *testing.T) {
	c := &cli{}
	args := c.globalFlags([]string{"--repo", "/srv/a", "--repo=/srv/b", "gen"})
	if c.root != "/srv/b" || strings.Join(args, " ") != "gen" {
		t.Fatalf("root %q args %v", c.root, args)
	}
	c = &cli{}
	if args := c.globalFlags([]string{"--repo"}); len(args) != 1 || c.root != "" {
		t.Fatalf("a lone --repo is left for the command to refuse: %v %q", args, c.root)
	}
	c = &cli{}
	fs := c.flags("db")
	pos, err := parse(fs, []string{"sum", "--repo", "/srv/c"})
	if err != nil || strings.Join(pos, " ") != "sum" || c.root != "/srv/c" {
		t.Fatalf("pos %v err %v root %q", pos, err, c.root)
	}
	if got := c.repo(); got != "/srv/c" {
		t.Fatalf("repo() = %s", got)
	}
}

// Without --repo the repository is SY_REPO, or the enclosing directory whose go.mod is module
// streamyard, so streamctl works from any directory of the tree.
func TestRepoIsFoundFromASubdirectory(t *testing.T) {
	t.Setenv("SY_REPO", "")
	abs, err := filepath.Abs(scRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	if got := (&cli{}).repo(); got != abs {
		t.Fatalf("from internal/streamctl: %s, want %s", got, abs)
	}
	t.Setenv("SY_REPO", "/srv/streamyard")
	if got := (&cli{}).repo(); got != "/srv/streamyard" {
		t.Fatalf("with SY_REPO: %s", got)
	}
}

func TestFlagsMayFollowPositionalArguments(t *testing.T) {
	c := &cli{}
	fs := c.flags("inspect")
	n := fs.Int("count", 20, "")
	decode := fs.Bool("decode", false, "")
	pos, err := parse(fs, []string{"orders.v2", "--count", "3", "--decode"})
	if err != nil || strings.Join(pos, ",") != "orders.v2" || *n != 3 || !*decode {
		t.Fatalf("pos %v count %d decode %v err %v", pos, *n, *decode, err)
	}
	fs = c.flags("dlq")
	dry := fs.Bool("dry-run", false, "")
	pos, err = parse(fs, []string{"redrive", "--dry-run", "orders-sink"})
	if err != nil || strings.Join(pos, ",") != "redrive,orders-sink" || !*dry {
		t.Fatalf("pos %v dry %v err %v", pos, *dry, err)
	}
	_, err = parse(c.flags("x"), []string{"--no-such-flag"})
	var ue usageError
	if !errors.As(err, &ue) {
		t.Fatalf("%v, want a usage error", err)
	}
}

// A failure the command has reported itself exits 1 without another line; any other error is
// printed once, without a repeated "streamctl:" prefix.
func TestFailuresExit1(t *testing.T) {
	register("test-fails-quietly", "test only", func(context.Context, *cli, []string) error { return errQuiet })
	register("test-fails", "test only", func(context.Context, *cli, []string) error {
		return errors.New("streamctl: replay: group orders-sink has 1 active member(s); stop its service first")
	})
	defer delete(commands, "test-fails-quietly")
	defer delete(commands, "test-fails")
	code, _, errOut := scRun(t, "test-fails-quietly")
	if code != 1 || errOut != "" {
		t.Fatalf("quiet: exit %d stderr %q", code, errOut)
	}
	code, _, errOut = scRun(t, "test-fails")
	if code != 1 || errOut != "replay: group orders-sink has 1 active member(s); stop its service first\n" {
		t.Fatalf("exit %d stderr %q", code, errOut)
	}
}

// The gate is the frozen sy-gate binary: SY_GATE, else sy-gate on PATH, else the image's copy.
func TestGatePath(t *testing.T) {
	t.Setenv("SY_GATE", "/opt/test/sy-gate")
	if gatePath() != "/opt/test/sy-gate" {
		t.Fatalf("with SY_GATE: %s", gatePath())
	}
	t.Setenv("SY_GATE", "")
	t.Setenv("PATH", t.TempDir())
	if gatePath() != "/opt/sy-tools/bin/sy-gate" {
		t.Fatalf("without: %s", gatePath())
	}
}

// verify exits with the gate's own exit code, so CI and graders see the gate's verdict.
func TestVerifyExitsWithTheGatesCode(t *testing.T) {
	dir := t.TempDir()
	gate := filepath.Join(dir, "sy-gate")
	script := "#!/bin/sh\necho \"FAIL C2-names  $3/internal/x.go:1: literal topic name\"\nexit 3\n"
	if err := os.WriteFile(gate, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("SY_GATE", gate)
	code, out, _ := scRun(t, "verify")
	abs, _ := filepath.Abs(scRepoRoot)
	if code != 3 || out != "FAIL C2-names  "+abs+"/internal/x.go:1: literal topic name\n" {
		t.Fatalf("exit %d, output %q", code, out)
	}
}

func TestDBSum(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "db", "migrations"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "db", "migrations", "0001_a.sql"), []byte("CREATE TABLE a (id int);\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	var out, errOut bytes.Buffer
	if code := Run([]string{"--repo", root, "db", "sum"}, &out, &errOut); code != 0 || out.String() != "db: db/migrations.sum written\n" {
		t.Fatalf("exit %d, %q %q", code, out.String(), errOut.String())
	}
	data, err := os.ReadFile(filepath.Join(root, "db", "migrations.sum"))
	if err != nil || !strings.Contains(string(data), "0001_a.sql ") {
		t.Fatalf("%s %v", data, err)
	}
}
