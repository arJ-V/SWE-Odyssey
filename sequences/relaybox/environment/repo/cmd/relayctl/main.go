// Command relayctl is relaybox's operator tool (README.md, "relayctl").
//
//	relayctl deploy (--all | --component NAME ...) [--repo DIR]   ship the tree: schema, streams, seed, ops, build
//	relayctl deploy --rehearse <git ref>                          rehearse the upgrade from <ref> to this tree
//	relayctl migrate [status | new NAME | sum]                    migrations (C4)
//	relayctl up [--no-dev] [--foreground] | down | status         run the processes of deploy/services.yaml
//	relayctl verify [--repo DIR]                                  the house rules (the gate)
//	relayctl proto-lint [--repo DIR] [--lock FILE] [--update]     API compatibility against api/proto.lock
//	relayctl gen                                                  gen/ and table_gen.go from their sources
//	relayctl mock-receiver (script | requests | clear) ...        the development receiver
//	relayctl clock (show | advance DURATION)                      the platform clock
//	relayctl dispatch (pause | resume | status | expedite T ...)  dispatching; expedite lanes (ADR 0014)
//	relayctl plans (list | create NAME --weight N)                plans (console, ADR 0011)
//	relayctl quotas (list | set TENANT --weight N)                tenants' dispatch quotas (console)
//	relayctl fairness-report [--since SEQ]                        dispatch_log per tenant
//	relayctl deliveries (show ID | list ... | requeue-dead ...)   deliveries
//	relayctl breaker show [ENDPOINT] | breaker policy ...         endpoint breakers; policies (ADR 0015)
//	relayctl emit --tenant T --type TYPE [--data JSON] [--count N] ingest events
//	relayctl verify-trace DELIVERY                                check the signatures the receiver got
//	relayctl audit outbox                                         events without an outbox row
//	relayctl ops (list | run)                                     the ops ledger (deploy/ops)
//	relayctl nats (streams | rm-stream NAME | lock)               JetStream streams
//	relayctl dev seed                                             a development tenant (db/seed/dev)
//
// Postgres and NATS come from the identity in the environment (PG*, NATS_*, RELAY_IDENTITY_FILE);
// the system's settings from deploy/env/relay.env.
package main

import (
	"bufio"
	"context"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"sort"
	"strings"
	"syscall"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// errUsage makes relayctl exit 2.
var errUsage = errors.New("usage")

// exitCode lets a command fail with a code of its own (verify: 1) without a message.
type exitCode int

func (e exitCode) Error() string { return fmt.Sprintf("exit %d", int(e)) }

type command struct {
	run   func(ctx context.Context, args []string) error
	usage string
}

// commands are relayctl's subcommands; a file of this package adds its own with register.
var commands = map[string]command{
	"deploy":          {cmdDeploy, "deploy (--all | --component NAME ...) [--repo DIR] | deploy --rehearse REF"},
	"migrate":         {cmdMigrate, "migrate [status | new NAME | sum]"},
	"up":              {cmdUp, "up [--no-dev] [--foreground] [--no-build]"},
	"down":            {cmdDown, "down"},
	"status":          {cmdStatus, "status"},
	"verify":          {cmdVerify, "verify [--repo DIR]"},
	"proto-lint":      {cmdProtoLint, "proto-lint [--repo DIR] [--lock FILE] [--update]"},
	"gen":             {cmdGen, "gen"},
	"mock-receiver":   {cmdMockReceiver, "mock-receiver (script KEY ... | requests [KEY] | clear [KEY])"},
	"clock":           {cmdClock, "clock (show | advance DURATION)"},
	"dispatch":        {cmdDispatch, "dispatch (pause [REASON] | resume | status | expedite TENANT (--for D | --until T | --clear))"},
	"plans":           {cmdPlans, "plans (list | create NAME --weight N [--description TEXT] | describe NAME TEXT)"},
	"quotas":          {cmdQuotas, "quotas (list | set TENANT --weight N [--max-in-flight M] [--note TEXT] | history TENANT | export | import FILE [--apply])"},
	"fairness-report": {cmdFairness, "fairness-report [--since SEQ]"},
	"deliveries":      {cmdDeliveries, "deliveries (show ID | list [--tenant T] [--endpoint E] [--state S] | requeue-dead [--endpoint E])"},
	"breaker":         {cmdBreaker, "breaker (show [ENDPOINT] | policy (show EP | set EP --trip-on C,... --until T [--note N] | clear EP))"},
	"emit":            {cmdEmit, "emit --tenant T --type TYPE [--data JSON] [--count N]"},
	"verify-trace":    {cmdVerifyTrace, "verify-trace DELIVERY"},
	"audit":           {cmdAudit, "audit outbox"},
	"ops":             {cmdOps, "ops (list | run)"},
	"nats":            {cmdNATS, "nats (streams | rm-stream NAME | lock)"},
	"dev":             {cmdDev, "dev seed"},
}

// register adds a subcommand (from an init function of the file that implements it).
func register(name string, c command) {
	if _, ok := commands[name]; ok {
		panic("relayctl: command " + name + " registered twice")
	}
	commands[name] = c
}

func main() {
	args := os.Args[1:]
	// Installed under the name proto-lint (the graders' frozen copy), it is `relayctl proto-lint`.
	if filepath.Base(os.Args[0]) == "proto-lint" {
		args = append([]string{"proto-lint"}, args...)
	}
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" || args[0] == "help" {
		usage()
		os.Exit(2)
	}
	cmd, ok := commands[args[0]]
	if !ok {
		fmt.Fprintf(os.Stderr, "relayctl: unknown command %q\n", args[0])
		usage()
		os.Exit(2)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	err := cmd.run(ctx, args[1:])
	stop()
	var code exitCode
	switch {
	case err == nil:
	case errors.As(err, &code):
		os.Exit(int(code))
	case errors.Is(err, errUsage) || errors.Is(err, flag.ErrHelp):
		fmt.Fprintf(os.Stderr, "usage: relayctl %s\n", cmd.usage)
		os.Exit(2)
	default:
		fmt.Fprintf(os.Stderr, "relayctl %s: %v\n", args[0], err)
		os.Exit(1)
	}
}

func usage() {
	fmt.Fprintln(os.Stderr, "usage: relayctl <command> ...; commands:")
	names := make([]string, 0, len(commands))
	for name := range commands {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		fmt.Fprintf(os.Stderr, "  relayctl %s\n", commands[name].usage)
	}
}

// repoRoot is the tree relayctl works on: --repo, else RELAY_REPO (bin/relayctl sets it), else
// the directory above the working directory that holds the module.
func repoRoot(flagValue string) (string, error) {
	if flagValue != "" {
		return filepath.Abs(flagValue)
	}
	if r := os.Getenv("RELAY_REPO"); r != "" {
		return filepath.Abs(r)
	}
	dir, err := os.Getwd()
	if err != nil {
		return "", err
	}
	for {
		if raw, err := os.ReadFile(filepath.Join(dir, "go.mod")); err == nil &&
			strings.Contains(string(raw), "module relaybox.invalid/relay\n") {
			return dir, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			return "", errors.New("not inside the relaybox repository (use --repo)")
		}
		dir = parent
	}
}

// loadEnv sets the system's settings from deploy/env/relay.env, without overriding the
// environment.
func loadEnv(repo string) {
	for key, value := range readEnvFile(filepath.Join(repo, "deploy", "env", "relay.env")) {
		if _, set := os.LookupEnv(key); !set {
			os.Setenv(key, value)
		}
	}
}

func readEnvFile(path string) map[string]string {
	out := map[string]string{}
	f, err := os.Open(path)
	if err != nil {
		return out
	}
	defer f.Close()
	scan := bufio.NewScanner(f)
	for scan.Scan() {
		line := strings.TrimSpace(scan.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if k, v, ok := strings.Cut(line, "="); ok {
			out[strings.TrimSpace(k)] = strings.TrimSpace(v)
		}
	}
	return out
}

// openDB connects as the environment's identity and starts the platform clock.
func openDB(ctx context.Context) (*pgxpool.Pool, error) {
	pool, err := store.Open(ctx, "relayctl", 8)
	if err != nil {
		return nil, err
	}
	if err := clock.Start(ctx, pool); err != nil {
		pool.Close()
		return nil, err
	}
	return pool, nil
}

// repoAndDB is the usual start of a command: the tree, its settings, the database.
func repoAndDB(ctx context.Context) (string, *pgxpool.Pool, error) {
	repo, err := repoRoot("")
	if err != nil {
		return "", nil, err
	}
	loadEnv(repo)
	pool, err := openDB(ctx)
	return repo, pool, err
}

// multiFlag collects a repeated flag.
type multiFlag []string

func (m *multiFlag) String() string     { return strings.Join(*m, ",") }
func (m *multiFlag) Set(v string) error { *m = append(*m, v); return nil }
