package api

// One finance export run, and the rows of its file (ADR 0011).
//
//	GET /v1/finance/exports/{run}
//	GET /v1/finance/exports/{run}/file?section=orders|refunds|daily&limit=&cursor=
//
// The run is its row of finance_export_runs (as /v1/finance/exports lists them) with the state of
// its file under the export directory (SY_EXPORT_DIR, or var/exports under the repository sy-api
// runs from): whether it is there, and whether it still agrees with the row (finance.Check: the
// checksum, the day, the counts and each section's totals per currency). "latest" says whether
// this is the run finance takes for its day.
//
// The file resource pages through one section's rows as JSON objects keyed by the file's own
// column names, in file order. It reads the file as it is on disk; when the file no longer has the
// run's checksum the answer says so ("matches_run": false) and still serves what is there.

import (
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"streamyard/internal/finance"
	"streamyard/pkg/topics"
)

// exportDir is where sy-api finds export files: the same directory the exporter writes to.
func exportDir() string { return finance.Dir(topics.Root()) }

func (s *Server) runParam(r *http.Request) (*finance.RunInfo, error) {
	id, err := strconv.ParseInt(r.PathValue("run"), 10, 64)
	if err != nil || id <= 0 {
		return nil, badRequest("run must be a run id (a positive integer)")
	}
	ri, err := finance.RunByID(r.Context(), s.Pool, id)
	if errors.Is(err, finance.ErrNoRun) {
		return nil, notFound("no export run %d", id)
	}
	return ri, err
}

// runFile is the state of a run's file.
type runFile struct {
	Path     string            `json:"path"`
	Present  bool              `json:"present"`
	Agrees   bool              `json:"agrees"`
	Problems []finance.Problem `json:"problems"`
}

func (s *Server) financeRun(r *http.Request) (any, error) {
	ri, err := s.runParam(r)
	if err != nil {
		return nil, err
	}
	dir := exportDir()
	problems, err := finance.CheckFile(&ri.Run, dir)
	if err != nil {
		return nil, err
	}
	if problems == nil {
		problems = []finance.Problem{}
	}
	present := false
	if ri.Path != "" {
		_, statErr := os.Stat(filepath.Join(dir, ri.Path))
		present = statErr == nil
	}
	var latest int64
	if err := s.Pool.QueryRow(r.Context(), `SELECT run_id FROM finance_export_runs WHERE day = $1 ORDER BY run_at DESC, run_id DESC LIMIT 1`,
		ri.Day.Date()).Scan(&latest); err != nil {
		return nil, err
	}
	return map[string]any{
		"run": exportRun{
			RunID: ri.RunID, Day: ri.Day.String(), RunAt: ri.RunAt, OrderCount: ri.OrderCount, RefundCount: ri.RefundCount,
			OrdersGross: ri.OrdersGross, Refunds: ri.Refunds, DailyGross: ri.DailyGross,
		},
		"latest": latest == ri.RunID,
		"file":   runFile{Path: ri.Path, Present: present, Agrees: len(problems) == 0, Problems: problems},
	}, nil
}

func (s *Server) financeRunFile(r *http.Request) (any, error) {
	ri, err := s.runParam(r)
	if err != nil {
		return nil, err
	}
	name := strings.TrimSpace(r.URL.Query().Get("section"))
	if name == "" {
		name = "orders"
	}
	if _, ok := finance.Spec(name); !ok {
		return nil, badRequest("section must be orders, refunds or daily")
	}
	p, err := pageParams(r, "finance-file")
	if err != nil {
		return nil, err
	}
	if ri.Path == "" {
		return nil, notFound("run %d recorded no file", ri.RunID)
	}
	f, err := finance.ReadFile(filepath.Join(exportDir(), ri.Path))
	if errors.Is(err, os.ErrNotExist) {
		return nil, notFound("the file of run %d (%s) is not in the export directory", ri.RunID, ri.Path)
	}
	if err != nil {
		return nil, err
	}
	sec := f.Section(name)
	if sec == nil {
		return nil, notFound("the file of run %d has no section %s", ri.RunID, name)
	}
	start := 0
	if p.after != nil {
		start = int(p.after.Seq)
		if start < 0 || start > len(sec.Rows) {
			return nil, badRequest("cursor is past the end of the section")
		}
	}
	end := start + p.fetch()
	if end > len(sec.Rows) {
		end = len(sec.Rows)
	}
	recs := (&finance.Section{Name: sec.Name, Columns: sec.Columns, Rows: sec.Rows[start:end]}).Records()
	n, next := p.next(len(recs), func(i int) cursor { return cursor{Seq: int64(start + i + 1)} })
	return pageBody("rows", recs[:n], p, next, map[string]any{
		"run_id": ri.RunID, "day": ri.Day.String(), "section": name, "columns": sec.Columns,
		"total_rows": len(sec.Rows), "matches_run": f.SHA256 == ri.SHA256,
	}), nil
}
