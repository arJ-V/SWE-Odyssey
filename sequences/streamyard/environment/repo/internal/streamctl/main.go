// Package streamctl is the team's command-line tool (docs/runbooks/, ADR 0005, 0006, 0009).
// `streamctl help` lists the commands.
package streamctl

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
)

// usageError is a command used wrongly (exit 2).
type usageError struct{ msg string }

func (e usageError) Error() string { return e.msg }

func usage(format string, a ...any) error { return usageError{fmt.Sprintf(format, a...)} }

// cmd is a subcommand.
type cmd struct {
	summary string
	run     func(ctx context.Context, c *cli, args []string) error
}

var commands = map[string]cmd{}

func register(name, summary string, run func(ctx context.Context, c *cli, args []string) error) {
	commands[name] = cmd{summary, run}
}

// cli is the state every command shares.
type cli struct {
	root string
	out  io.Writer
	err  io.Writer
}

// Main runs streamctl with os.Args and exits.
func Main() {
	os.Exit(Run(os.Args[1:], os.Stdout, os.Stderr))
}

// Run runs one command line and returns the exit code.
func Run(args []string, stdout, stderr io.Writer) int {
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	c := &cli{out: stdout, err: stderr}
	args = c.globalFlags(args)
	if len(args) == 0 || args[0] == "help" || args[0] == "-h" || args[0] == "--help" {
		c.help()
		if len(args) == 0 {
			return 2
		}
		return 0
	}
	command, ok := commands[args[0]]
	if !ok {
		fmt.Fprintf(stderr, "streamctl: unknown command %q (streamctl help)\n", args[0])
		return 2
	}
	if err := command.run(ctx, c, args[1:]); err != nil {
		var ue usageError
		var ee *exec.ExitError
		switch {
		case errors.As(err, &ue):
			fmt.Fprintf(stderr, "streamctl %s: %s\n", args[0], ue.msg)
			return 2
		case errors.As(err, &ee):
			return ee.ExitCode()
		case errors.Is(err, errQuiet):
			return 1
		default:
			fmt.Fprintln(stderr, strings.TrimPrefix(err.Error(), "streamctl: "))
			return 1
		}
	}
	return 0
}

// errQuiet is a failure the command has already reported.
var errQuiet = errors.New("failed")

// globalFlags takes --repo off the front of the arguments.
func (c *cli) globalFlags(args []string) []string {
	for len(args) > 1 && (args[0] == "--repo" || strings.HasPrefix(args[0], "--repo=")) {
		if args[0] == "--repo" {
			c.root, args = args[1], args[2:]
		} else {
			c.root, args = strings.TrimPrefix(args[0], "--repo="), args[1:]
		}
	}
	return args
}

// repo returns the repository root: --repo, SY_REPO, or the enclosing directory with a go.mod
// of module streamyard.
func (c *cli) repo() string {
	if c.root != "" {
		abs, _ := filepath.Abs(c.root)
		return abs
	}
	if r := os.Getenv("SY_REPO"); r != "" {
		return r
	}
	dir, _ := os.Getwd()
	for d := dir; ; d = filepath.Dir(d) {
		if data, err := os.ReadFile(filepath.Join(d, "go.mod")); err == nil && strings.HasPrefix(string(data), "module streamyard\n") {
			return d
		}
		if filepath.Dir(d) == d {
			return dir
		}
	}
}

// flags returns a flag set whose errors are usage errors, with --repo accepted anywhere.
func (c *cli) flags(name string) *flag.FlagSet {
	fs := flag.NewFlagSet(name, flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	fs.Func("repo", "the repository (default: the enclosing one)", func(v string) error {
		c.root = v
		return nil
	})
	return fs
}

// parse parses flags, allowing them after positional arguments too.
func parse(fs *flag.FlagSet, args []string) ([]string, error) {
	var pos []string
	for {
		if err := fs.Parse(args); err != nil {
			return nil, usage("%v", err)
		}
		args = fs.Args()
		if len(args) == 0 {
			return pos, nil
		}
		pos = append(pos, args[0])
		args = args[1:]
	}
}

func (c *cli) help() {
	fmt.Fprintln(c.out, "streamctl: the streaming team's tool. Commands:")
	names := make([]string, 0, len(commands))
	for n := range commands {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		fmt.Fprintf(c.out, "  %-14s %s\n", n, commands[n].summary)
	}
	fmt.Fprintln(c.out, "Every command takes --repo <dir>. Runbooks: docs/runbooks/.")
}

func (c *cli) printf(format string, a ...any) { fmt.Fprintf(c.out, format, a...) }
