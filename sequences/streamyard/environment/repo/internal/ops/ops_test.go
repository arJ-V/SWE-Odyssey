package ops_test

// The registry of operations that `go` ops steps run (ADR 0005), and the ledger's use of it: a
// step naming an operation sy-ops does not have would fail in the middle of a deploy, after the
// steps before it were applied.

import (
	"context"
	"errors"
	"sort"
	"strings"
	"testing"

	"streamyard/internal/ops"
	"streamyard/pkg/ledger"
)

const repoRoot = "../.."

func registered() map[string]string {
	out := map[string]string{}
	for _, o := range ops.List() {
		out[o[0]] = o[1]
	}
	return out
}

func TestListIsSortedAndDescribed(t *testing.T) {
	list := ops.List()
	names := make([]string, 0, len(list))
	for _, o := range list {
		names = append(names, o[0])
		if strings.TrimSpace(o[1]) == "" {
			t.Errorf("%s has no description (sy-ops list shows it)", o[0])
		}
		if o[0] != strings.ToLower(o[0]) || strings.ContainsAny(o[0], " _") {
			t.Errorf("%q: operation names are lower-case words joined by hyphens", o[0])
		}
	}
	if !sort.StringsAreSorted(names) {
		t.Errorf("not sorted: %v", names)
	}
	for _, want := range []string{"backfill-daily-currency", "reindex-dead-letters"} {
		if _, ok := registered()[want]; !ok {
			t.Errorf("%s is not registered", want)
		}
	}
}

// Every `go` step of the repository's ledger names a registered operation.
func TestEveryGoStepNamesARegisteredOperation(t *testing.T) {
	steps, err := ledger.Load(repoRoot)
	if err != nil {
		t.Fatal(err)
	}
	ops := registered()
	for _, s := range steps {
		if s.Kind != "go" {
			continue
		}
		if _, ok := ops[s.Op]; !ok {
			t.Errorf("%s runs operation %q, which internal/ops does not register", s.Name, s.Op)
		}
	}
}

func TestRunOfAnUnknownOperation(t *testing.T) {
	err := ops.Run(context.Background(), &ops.Env{}, "rebuild-everything", nil)
	if err == nil || !strings.Contains(err.Error(), `no operation "rebuild-everything" (sy-ops list)`) {
		t.Fatalf("%v", err)
	}
}

func TestRunPassesTheEnvAndArguments(t *testing.T) {
	var gotEnv *ops.Env
	var gotArgs []string
	ops.Register("test-echo-args", "records what it was given (test only)", func(_ context.Context, env *ops.Env, args []string) error {
		gotEnv, gotArgs = env, args
		if len(args) > 0 && args[0] == "fail" {
			return errors.New("asked to fail")
		}
		return nil
	})
	env := &ops.Env{Root: "/srv/streamyard", Step: "0960_test_echo"}
	if err := ops.Run(context.Background(), env, "test-echo-args", []string{"--day", "2026-06-09"}); err != nil {
		t.Fatal(err)
	}
	if gotEnv != env || strings.Join(gotArgs, " ") != "--day 2026-06-09" {
		t.Fatalf("env %+v args %v", gotEnv, gotArgs)
	}
	if err := ops.Run(context.Background(), env, "test-echo-args", []string{"fail"}); err == nil || err.Error() != "asked to fail" {
		t.Fatalf("the operation's error was not returned as it is: %v", err)
	}
}

func TestRegisteringANameTwicePanics(t *testing.T) {
	noop := func(context.Context, *ops.Env, []string) error { return nil }
	ops.Register("test-registered-once", "a test operation", noop)
	defer func() {
		if r := recover(); r == nil || !strings.Contains(r.(string), "test-registered-once registered twice") {
			t.Fatalf("recovered %v", r)
		}
	}()
	ops.Register("test-registered-once", "again", noop)
}
