package main

import (
	"bytes"
	"context"
	"errors"
	"flag"
	"fmt"
	"go/format"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"gopkg.in/yaml.v3"

	"relaybox.invalid/relay/tools/protolint"
)

func cmdVerify(ctx context.Context, args []string) error {
	fs := flag.NewFlagSet("verify", flag.ContinueOnError)
	repoFlag := fs.String("repo", "", "the tree to check (default: this repository)")
	if err := fs.Parse(args); err != nil || fs.NArg() > 0 {
		return errUsage
	}
	repo, err := repoRoot(*repoFlag)
	if err != nil {
		return err
	}
	gate, err := gateBinary()
	if err != nil {
		return err
	}
	cmd := exec.CommandContext(ctx, gate, "--repo", repo)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	if err := cmd.Run(); err != nil {
		var exit *exec.ExitError
		if errors.As(err, &exit) {
			return exitCode(exit.ExitCode())
		}
		return fmt.Errorf("%s: %w", gate, err)
	}
	return nil
}

// gateBinary is the house gate, relay-gate (installed with the toolchain, like protoc; its rules:
// `relay-gate rules`; its exemptions: tools/gate/allowlist.yaml). RELAY_GATE names another copy.
func gateBinary() (string, error) {
	if path := os.Getenv("RELAY_GATE"); path != "" {
		return path, nil
	}
	if path, err := exec.LookPath("relay-gate"); err == nil {
		return path, nil
	}
	const installed = "/opt/relay-tools/bin/relay-gate"
	if _, err := os.Stat(installed); err == nil {
		return installed, nil
	}
	return "", errors.New("relay-gate is not installed (expected on PATH or at " + installed + ")")
}

func cmdProtoLint(ctx context.Context, args []string) error {
	fs := flag.NewFlagSet("proto-lint", flag.ContinueOnError)
	repoFlag := fs.String("repo", "", "the tree whose protos are checked (default: this repository)")
	lock := fs.String("lock", "", "the lock to check against (default: <repo>/api/proto.lock)")
	update := fs.Bool("update", false, "record the current API in api/proto.lock (only when it is compatible)")
	if err := fs.Parse(args); err != nil || fs.NArg() > 0 {
		return errUsage
	}
	repo, err := repoRoot(*repoFlag)
	if err != nil {
		return err
	}
	lockPath := *lock
	if lockPath == "" {
		lockPath = filepath.Join(repo, "api", "proto.lock")
	}
	api, err := protolint.Load(repo)
	if err != nil {
		return err
	}
	old, err := protolint.ReadLock(lockPath)
	if err != nil {
		return err
	}
	findings := protolint.Compare(old, api)
	for _, f := range findings {
		fmt.Printf("FAIL H2-proto-compat  %s: %s\n", f.Where, f.What)
	}
	fmt.Fprintf(os.Stderr, "proto-lint: %d finding(s)\n", len(findings))
	if len(findings) > 0 {
		return exitCode(1)
	}
	if *update {
		if err := protolint.WriteLock(filepath.Join(repo, "api", "proto.lock"), protolint.LockOf(api)); err != nil {
			return err
		}
		fmt.Println("api/proto.lock updated")
	}
	return nil
}

// cmdGen regenerates what is generated: gen/relay/v1 from api/relay/v1 (protoc with the Go and
// gRPC plugins), internal/breaker/table_gen.go from machine.yaml, and api/gen.sum.
func cmdGen(ctx context.Context, args []string) error {
	if len(args) > 0 {
		return errUsage
	}
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	protos, err := filepath.Glob(filepath.Join(repo, "api", "relay", "v1", "*.proto"))
	if err != nil || len(protos) == 0 {
		return fmt.Errorf("no protos in api/relay/v1")
	}
	sort.Strings(protos)
	out := filepath.Join(repo, "gen", "relay", "v1")
	if err := os.RemoveAll(out); err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Join(repo, "gen"), 0o755); err != nil {
		return err
	}
	protoc := append([]string{"-I", filepath.Join(repo, "api"), "-I", "/usr/include",
		"--go_out=" + filepath.Join(repo, "gen"), "--go_opt=paths=source_relative",
		"--go-grpc_out=" + filepath.Join(repo, "gen"), "--go-grpc_opt=paths=source_relative"}, protos...)
	cmd := exec.CommandContext(ctx, "protoc", protoc...)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("protoc: %w", err)
	}
	if err := genBreakerTable(repo); err != nil {
		return err
	}
	sum, err := genSum(repo)
	if err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(repo, "api", "gen.sum"), []byte(sum), 0o644); err != nil {
		return err
	}
	fmt.Println("gen: gen/relay/v1, internal/breaker/table_gen.go and api/gen.sum written")
	return nil
}

// machine is internal/breaker/machine.yaml.
type machine struct {
	States           []string `yaml:"states"`
	Initial          string   `yaml:"initial"`
	FailureThreshold int      `yaml:"failure_threshold"`
	FailureWindow    string   `yaml:"failure_window"`
	Cooldown         struct {
		Base   string `yaml:"base"`
		Factor int    `yaml:"factor"`
		Cap    string `yaml:"cap"`
	} `yaml:"cooldown"`
	TripOn      []string `yaml:"trip_on"`
	Transitions []struct {
		From string `yaml:"from"`
		To   string `yaml:"to"`
		On   string `yaml:"on"`
	} `yaml:"transitions"`
}

func seconds(field, value string) (string, error) {
	d, err := time.ParseDuration(value)
	if err != nil {
		return "", fmt.Errorf("machine.yaml %s: %w", field, err)
	}
	return fmt.Sprintf("%d * time.Second", int64(d/time.Second)), nil
}

func camel(s string) string {
	var b strings.Builder
	for _, part := range strings.Split(s, "_") {
		if part != "" {
			b.WriteString(strings.ToUpper(part[:1]) + part[1:])
		}
	}
	return b.String()
}

func genBreakerTable(repo string) error {
	raw, err := os.ReadFile(filepath.Join(repo, "internal", "breaker", "machine.yaml"))
	if err != nil {
		return err
	}
	var m machine
	if err := yaml.Unmarshal(raw, &m); err != nil {
		return fmt.Errorf("machine.yaml: %w", err)
	}
	window, err := seconds("failure_window", m.FailureWindow)
	if err != nil {
		return err
	}
	base, err := seconds("cooldown.base", m.Cooldown.Base)
	if err != nil {
		return err
	}
	capValue, err := seconds("cooldown.cap", m.Cooldown.Cap)
	if err != nil {
		return err
	}
	var b bytes.Buffer
	b.WriteString("// Code generated by relayctl gen from internal/breaker/machine.yaml. DO NOT EDIT.\n\n")
	b.WriteString("package breaker\n\nimport \"time\"\n\n// The breaker's states.\nconst (\n")
	for _, s := range m.States {
		fmt.Fprintf(&b, "State%s = %q\n", camel(s), s)
	}
	b.WriteString(")\n\n// Initial is the state of a new endpoint's breaker.\n")
	fmt.Fprintf(&b, "const Initial = %q\n\n", m.Initial)
	b.WriteString("// FailureThreshold failures within FailureWindow open a closed breaker.\nconst (\n")
	fmt.Fprintf(&b, "FailureThreshold = %d\nFailureWindow = %s\n)\n\n", m.FailureThreshold, window)
	b.WriteString("// The cooldown before an open breaker goes half-open: CooldownBase, multiplied by\n")
	b.WriteString("// CooldownFactor for every consecutive open before this one, at most CooldownCap.\nconst (\n")
	fmt.Fprintf(&b, "CooldownBase = %s\nCooldownFactor = %d\nCooldownCap = %s\n)\n\n", base, m.Cooldown.Factor, capValue)
	b.WriteString("// TripOn holds the outcome classes that count against an endpoint.\nvar TripOn = map[string]bool{\n")
	trip := append([]string(nil), m.TripOn...)
	sort.Strings(trip)
	for _, c := range trip {
		fmt.Fprintf(&b, "%q: true,\n", c)
	}
	b.WriteString("}\n\n// Transition is one edge of the machine.\ntype Transition struct{ From, To, On string }\n\n")
	b.WriteString("// Transitions are the machine's edges.\nvar Transitions = []Transition{\n")
	for _, t := range m.Transitions {
		fmt.Fprintf(&b, "{From: %q, To: %q, On: %q},\n", t.From, t.To, t.On)
	}
	b.WriteString("}\n")
	src, err := format.Source(b.Bytes())
	if err != nil {
		return fmt.Errorf("table_gen.go: %w", err)
	}
	return os.WriteFile(filepath.Join(repo, "internal", "breaker", "table_gen.go"), src, 0o644)
}
