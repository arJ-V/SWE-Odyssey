package procs

import (
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"streamyard/pkg/topics"
)

func writeFile(t *testing.T, path, body string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
}

// deadPID returns the pid of a process that has exited.
func deadPID(t *testing.T) int {
	t.Helper()
	cmd := exec.Command("true")
	if err := cmd.Run(); err != nil {
		t.Skip("no true(1):", err)
	}
	return cmd.Process.Pid
}

func TestInstancesAndStrays(t *testing.T) {
	root := t.TempDir()
	svcs := &topics.Services{Services: []topics.ServiceSpec{
		{Name: "sy-orders", Cmd: "sy-orders", Replicas: 2},
		{Name: "sy-api", Cmd: "sy-api"},
	}}
	writeFile(t, filepath.Join(RunDir(root), "sy-orders.1.pid"), strconv.Itoa(os.Getpid())+"\n")
	writeFile(t, filepath.Join(RunDir(root), "sy-orders.2.pid"), strconv.Itoa(deadPID(t)))
	writeFile(t, filepath.Join(LogDir(root), "sy-orders.1.log"), "{}\n")
	writeFile(t, filepath.Join(RunDir(root), "sy-legacy.1.pid"), strconv.Itoa(os.Getpid()))
	writeFile(t, filepath.Join(RunDir(root), "notes.txt"), "")

	insts := Instances(root, svcs)
	var got []string
	for _, i := range insts {
		got = append(got, i.Name()+"="+i.State())
	}
	if strings.Join(got, " ") != "sy-orders.1=running sy-orders.2=exited sy-api.1=stopped" {
		t.Fatalf("instances: %v", got)
	}
	if insts[0].PID != os.Getpid() || insts[0].Since.IsZero() || insts[0].LogSize != 3 || insts[2].LogSize != -1 {
		t.Errorf("sy-orders.1: %+v, sy-api.1: %+v", insts[0], insts[2])
	}
	strays := Strays(root, svcs)
	if len(strays) != 1 || strays[0].Name() != "sy-legacy.1" || !strays[0].Alive {
		t.Errorf("strays: %+v", strays)
	}
}

func TestBinaries(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "go.mod"), "module streamyard\n")
	writeFile(t, filepath.Join(root, "cmd/sy-orders/main.go"), "package main\n")
	writeFile(t, filepath.Join(root, "internal/orders/sink.go"), "package orders\n")
	writeFile(t, filepath.Join(root, "internal/orders/README.md"), "not a source\n")
	writeFile(t, filepath.Join(root, "build/sy-orders"), "")
	writeFile(t, filepath.Join(root, "build/sy-api"), "")
	svcs := &topics.Services{Services: []topics.ServiceSpec{{Name: "sy-orders", Cmd: "sy-orders"}, {Name: "sy-api", Cmd: "sy-api"},
		{Name: "sy-audit", Cmd: "sy-audit"}}}
	now := time.Now()
	for path, at := range map[string]time.Time{
		"go.mod": now.Add(-3 * time.Hour), "cmd/sy-orders/main.go": now.Add(-3 * time.Hour),
		"internal/orders/sink.go": now.Add(-time.Hour), "internal/orders/README.md": now,
		"build/sy-orders": now.Add(-2 * time.Hour), "build/sy-api": now.Add(-30 * time.Minute),
	} {
		if err := os.Chtimes(filepath.Join(root, path), at, at); err != nil {
			t.Fatal(err)
		}
	}
	bins, newest, err := Binaries(root, svcs)
	if err != nil {
		t.Fatal(err)
	}
	if newest != filepath.Join("internal", "orders", "sink.go") {
		t.Errorf("newest source %s", newest)
	}
	if !bins[0].Stale || bins[1].Stale || !bins[2].Built.IsZero() {
		t.Errorf("binaries: %+v", bins)
	}
}

func TestScanLog(t *testing.T) {
	path := filepath.Join(t.TempDir(), "sy-orders.1.log")
	lines := []string{
		`{"time":"2026-06-09T12:00:00Z","level":"INFO","msg":"consumer starting","service":"sy-orders"}`,
		`{"time":"2026-06-09T12:00:01Z","level":"WARN","msg":"handler failed; retrying","partition":2,"offset":40}`,
		`panic: runtime error`,
		`{"time":"2026-06-09T12:00:02Z","level":"ERROR","msg":"exiting","err":"pg: connection refused"}`,
		`{"time":"2026-06-09T12:00:03Z","level":"INFO","msg":"stopped"}`,
	}
	writeFile(t, path, strings.Join(lines, "\n")+"\n")
	s, err := ScanLog(path, 0)
	if err != nil {
		t.Fatal(err)
	}
	if s.Lines != 4 || s.Unparsed != 1 || s.Count("info") != 2 || s.Count("WARN") != 1 || s.Count("ERROR") != 1 {
		t.Errorf("counts: %+v", s)
	}
	if s.LastWarn == nil || s.LastWarn.Msg != "handler failed; retrying" || s.LastWarn.Attrs["offset"] != float64(40) {
		t.Errorf("last warning: %+v", s.LastWarn)
	}
	if s.LastError == nil || s.LastError.Attrs["err"] != "pg: connection refused" || !s.Last.Equal(time.Date(2026, 6, 9, 12, 0, 3, 0, time.UTC)) {
		t.Errorf("last error %+v, last %s", s.LastError, s.Last)
	}
	// A window that starts inside a line skips that line.
	tail := int64(len(lines[3]) + len(lines[4]) + 2 + 5)
	s, err = ScanLog(path, tail)
	if err != nil {
		t.Fatal(err)
	}
	if s.Lines != 2 || s.Unparsed != 0 || s.LastWarn != nil || s.Read != tail || s.Size <= tail {
		t.Errorf("tail: %+v", s)
	}
	if _, err := ScanLog(filepath.Join(t.TempDir(), "none.log"), 0); !os.IsNotExist(err) {
		t.Errorf("missing log: %v", err)
	}
}

func TestParseLogLine(t *testing.T) {
	for _, line := range []string{"", "plain text", "{not json", `{"service":"sy-api"}`} {
		if _, ok := ParseLogLine([]byte(line)); ok {
			t.Errorf("%q parsed", line)
		}
	}
	l, ok := ParseLogLine([]byte(`  {"level":"warn","msg":"slow","took":"3s"}  `))
	if !ok || l.Level != "WARN" || l.Msg != "slow" || l.Attrs["took"] != "3s" || !l.Time.IsZero() {
		t.Errorf("%+v %v", l, ok)
	}
}
