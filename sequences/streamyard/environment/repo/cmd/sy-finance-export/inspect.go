package main

// Read-only modes of sy-finance-export. Without them the command exports (main.go) exactly as it
// always has; with one of them it writes nothing, neither a file nor a run row.
//
//	sy-finance-export --check --day D | --from D --to D   check the latest run of each day against its file
//	sy-finance-export --check --run N                     check one run
//	sy-finance-export --show N [--format csv|json|jsonl|summary]
//	                                                      print run N's file
//	sy-finance-export --diff OLD,NEW [--max K]            what changed between two runs' files
//
// --dir overrides the export directory for these modes (default: SY_EXPORT_DIR, or var/exports).
// --check exits 1 when any run disagrees with its file; the others exit 1 only on errors.

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/internal/finance"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/topics"
)

var (
	checkFlag  = flag.Bool("check", false, "check runs against their files instead of exporting (with --day, --from/--to or --run)")
	runFlag    = flag.Int64("run", 0, "with --check: the run to check")
	showFlag   = flag.Int64("show", 0, "print this run's file instead of exporting")
	formatFlag = flag.String("format", "csv", "with --show: csv, json, jsonl or summary")
	diffFlag   = flag.String("diff", "", "OLD,NEW: compare two runs' files instead of exporting")
	maxFlag    = flag.Int("max", 20, "with --diff: rows of each kind to print per section (0: all)")
	dirFlag    = flag.String("dir", "", "export directory for --check, --show and --diff (default SY_EXPORT_DIR or var/exports)")
)

// readOnly reports whether a read-only mode was asked for. --run alone counts, so that it is
// refused (it goes with --check) rather than ignored by an export.
func readOnly() bool { return *checkFlag || *showFlag != 0 || *diffFlag != "" || *runFlag != 0 }

// modeError says which read-only flags cannot be combined.
func modeError() error {
	n := 0
	for _, on := range []bool{*checkFlag, *showFlag != 0, *diffFlag != ""} {
		if on {
			n++
		}
	}
	if n > 1 {
		return errors.New("give one of --check, --show and --diff")
	}
	if *runFlag != 0 && !*checkFlag {
		return errors.New("--run goes with --check")
	}
	return nil
}

func exportDir() string {
	if *dirFlag != "" {
		return *dirFlag
	}
	return finance.Dir(topics.Root())
}

// inspect runs the read-only mode asked for. first and last are the --day or --from/--to days
// (empty when not given).
func inspect(ctx context.Context, pool *pgxpool.Pool, out io.Writer, first, last string) error {
	if err := modeError(); err != nil {
		return err
	}
	switch {
	case *checkFlag:
		return check(ctx, pool, out, first, last)
	case *showFlag != 0:
		return show(ctx, pool, out, *showFlag, *formatFlag)
	default:
		old, new, err := parsePair(*diffFlag)
		if err != nil {
			return err
		}
		return diff(ctx, pool, out, old, new, *maxFlag)
	}
}

// errDisagrees makes --check exit 1 after it has printed every run.
var errDisagrees = errors.New("some runs disagree with their files")

func check(ctx context.Context, pool *pgxpool.Pool, out io.Writer, first, last string) error {
	var runs []*finance.RunInfo
	switch {
	case *runFlag != 0:
		ri, err := finance.RunByID(ctx, pool, *runFlag)
		if err != nil {
			return fmt.Errorf("run %d: %w", *runFlag, err)
		}
		runs = []*finance.RunInfo{ri}
	case first != "" && last != "":
		d, err := eventtime.ParseDay(first)
		if err != nil {
			return err
		}
		e, err := eventtime.ParseDay(last)
		if err != nil {
			return err
		}
		if e.Before(d) {
			return fmt.Errorf("--to %s is before --from %s", e, d)
		}
		if runs, err = finance.Runs(ctx, pool, d, e, true); err != nil {
			return err
		}
		have := map[string]bool{}
		for _, ri := range runs {
			have[ri.Day.String()] = true
		}
		for ; !e.Before(d); d = d.Next() {
			if !have[d.String()] {
				fmt.Fprintf(out, "%s no run\n", d)
			}
		}
	default:
		return errors.New("--check needs --day, --from and --to, or --run")
	}
	dir := exportDir()
	bad := 0
	for _, ri := range runs {
		problems, err := finance.CheckFile(&ri.Run, dir)
		if err != nil {
			return fmt.Errorf("run %d: %w", ri.RunID, err)
		}
		if len(problems) == 0 {
			fmt.Fprintf(out, "%s run %d: ok (%d orders, %d refunds, %s)\n", ri.Day, ri.RunID, ri.OrderCount, ri.RefundCount, ri.Path)
			continue
		}
		bad++
		fmt.Fprintf(out, "%s run %d: %d problem(s)\n", ri.Day, ri.RunID, len(problems))
		for _, p := range problems {
			fmt.Fprintf(out, "  %s\n", p)
		}
	}
	if bad > 0 {
		return errDisagrees
	}
	return nil
}

// readRun reads a run's file, raw and parsed.
func readRun(ctx context.Context, pool *pgxpool.Pool, id int64) (*finance.RunInfo, *finance.File, []byte, error) {
	ri, err := finance.RunByID(ctx, pool, id)
	if err != nil {
		return nil, nil, nil, fmt.Errorf("run %d: %w", id, err)
	}
	if ri.Path == "" {
		return nil, nil, nil, fmt.Errorf("run %d recorded no file", id)
	}
	raw, err := os.ReadFile(filepath.Join(exportDir(), ri.Path))
	if err != nil {
		return nil, nil, nil, fmt.Errorf("run %d: %w", id, err)
	}
	f, err := finance.ParseFile(raw)
	if err != nil {
		return nil, nil, nil, fmt.Errorf("run %d: %w", id, err)
	}
	return ri, f, raw, nil
}

func show(ctx context.Context, pool *pgxpool.Pool, out io.Writer, id int64, format string) error {
	ri, f, raw, err := readRun(ctx, pool, id)
	if err != nil {
		return err
	}
	if f.SHA256 != ri.SHA256 {
		fmt.Fprintf(os.Stderr, "sy-finance-export: warning: the file of run %d no longer has the run's checksum\n", id)
	}
	return finance.RenderFile(out, format, f, raw)
}

func diff(ctx context.Context, pool *pgxpool.Pool, out io.Writer, oldID, newID int64, max int) error {
	a, fa, _, err := readRun(ctx, pool, oldID)
	if err != nil {
		return err
	}
	b, fb, _, err := readRun(ctx, pool, newID)
	if err != nil {
		return err
	}
	fmt.Fprintf(out, "run %d (%s, %s) -> run %d (%s, %s)\n", a.RunID, a.Day, a.RunAt.Format("2006-01-02 15:04:05Z"),
		b.RunID, b.Day, b.RunAt.Format("2006-01-02 15:04:05Z"))
	if a.Day != b.Day {
		fmt.Fprintln(out, "note: the runs are of different days")
	}
	finance.WriteDiff(out, finance.Diff(fa, fb), max)
	return nil
}

// parsePair reads "OLD,NEW" run ids.
func parsePair(s string) (int64, int64, error) {
	parts := strings.Split(s, ",")
	if len(parts) != 2 {
		return 0, 0, fmt.Errorf("--diff wants OLD,NEW (two run ids), not %q", s)
	}
	var ids [2]int64
	for i, p := range parts {
		n, err := strconv.ParseInt(strings.TrimSpace(p), 10, 64)
		if err != nil || n <= 0 {
			return 0, 0, fmt.Errorf("--diff: %q is not a run id", p)
		}
		ids[i] = n
	}
	return ids[0], ids[1], nil
}
