//go:build integration

package finance_test

// Runs written by Export, read back: every run agrees with its own file whatever columns the
// export writes; runs are found by id and by day; and two runs of a day diff as the tables
// changed between them. Uses the world of export_integration_test.go.

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"streamyard/internal/finance"
	"streamyard/pkg/eventtime"
)

func eur() *string { s := "EUR"; return &s }

func TestEveryRunAgreesWithItsFile(t *testing.T) {
	w := newWorld(t)
	w.order("O-40801", "201", "2026-06-09T10:00:00Z", 1999)
	w.order("O-40802", "209", "2026-06-08T22:30:00Z", 350)  // the 9th in Vienna
	w.order("O-40803", "212", "2026-06-09T23:30:00Z", 4500) // the 10th in London
	w.refund("R-40801", "O-40801", "2026-06-09T15:00:00Z", "EUR", 500)
	w.daily("201", "2026-06-09", 1, 1999, eur())
	w.daily("209", "2026-06-09", 1, 350, nil)
	for _, day := range []string{"2026-06-08", "2026-06-09", "2026-06-10", "2026-06-11"} {
		run, _ := w.export(day)
		p, err := finance.CheckFile(run, w.out)
		if err != nil || len(p) != 0 {
			t.Errorf("%s run %d: %v %v", day, run.RunID, p, err)
		}
		f, err := finance.ReadFile(filepath.Join(w.out, run.Path))
		if err != nil {
			t.Fatal(err)
		}
		for _, spec := range finance.SectionSpecs {
			s := f.Section(spec.Name)
			if s == nil || s.Col(spec.Key) != 0 || s.Col(spec.Amount) < 0 || s.Col(spec.Currency) < 0 {
				t.Fatalf("%s: section %s does not have the columns finance reconciles on: %v", day, spec.Name, s)
			}
		}
	}
}

func TestRunsByIDAndDay(t *testing.T) {
	w := newWorld(t)
	ctx := context.Background()
	w.order("O-40811", "201", "2026-06-09T10:00:00Z", 1999)
	first, _ := w.export("2026-06-09")
	second, _ := w.export("2026-06-09")
	other, _ := w.export("2026-06-10")

	ri, err := finance.RunByID(ctx, w.pool, second.RunID)
	if err != nil || ri.Day.String() != "2026-06-09" || ri.Path != second.Path || ri.SHA256 != second.SHA256 ||
		ri.OrderCount != 1 || ri.OrdersGross["EUR"] != 1999 || ri.RunAt.IsZero() || ri.RunAt.Location().String() != "UTC" {
		t.Fatalf("run %+v %v", ri, err)
	}
	if _, err := finance.RunByID(ctx, w.pool, other.RunID+100); !errors.Is(err, finance.ErrNoRun) {
		t.Fatalf("no such run: %v", err)
	}
	d9, _ := eventtime.ParseDay("2026-06-09")
	d10, _ := eventtime.ParseDay("2026-06-10")
	all, err := finance.Runs(ctx, w.pool, d9, d10, false)
	if err != nil || len(all) != 3 || all[0].RunID != first.RunID || all[1].RunID != second.RunID || all[2].RunID != other.RunID {
		t.Fatalf("every run, by day and oldest first: %v %v", all, err)
	}
	latest, err := finance.Runs(ctx, w.pool, d9, d10, true)
	if err != nil || len(latest) != 2 || latest[0].RunID != second.RunID || latest[1].RunID != other.RunID {
		t.Fatalf("the latest of each day: %v %v", latest, err)
	}
	if l, err := finance.Latest(ctx, w.pool, d9); err != nil || l.RunID != latest[0].RunID {
		t.Fatalf("Runs(latestOnly) and Latest disagree: %v %v", l, err)
	}
	if none, err := finance.Runs(ctx, w.pool, d10.Next(), d10.Next(), true); err != nil || len(none) != 0 {
		t.Fatalf("a day without runs: %v %v", none, err)
	}
}

func TestTwoRunsOfADayDiff(t *testing.T) {
	w := newWorld(t)
	w.order("O-40821", "201", "2026-06-09T10:00:00Z", 1999)
	w.order("O-40822", "212", "2026-06-09T11:00:00Z", 4500)
	w.daily("201", "2026-06-09", 1, 1999, eur())
	before, _ := w.export("2026-06-09")
	again, _ := w.export("2026-06-09")
	read := func(r *finance.Run) *finance.File {
		f, err := finance.ReadFile(filepath.Join(w.out, r.Path))
		if err != nil {
			t.Fatal(err)
		}
		return f
	}
	for _, d := range finance.Diff(read(before), read(again)) {
		if !d.Empty() {
			t.Fatalf("a re-run with nothing changed: %s %+v", d.Section, d)
		}
	}
	// Between runs: an order landed late, one was cancelled, a refund was created and the daily
	// total moved.
	w.order("O-40823", "201", "2026-06-09T18:00:00Z", 250)
	if _, err := w.pool.Exec(context.Background(), `UPDATE orders SET status = 'cancelled', cancelled_at = '2026-06-09T12:00:00Z' WHERE order_id = 'O-40822'`); err != nil {
		t.Fatal(err)
	}
	w.refund("R-40821", "O-40821", "2026-06-09T16:00:00Z", "EUR", 1999)
	if _, err := w.pool.Exec(context.Background(), `UPDATE store_daily_totals SET orders = 2, gross_minor = 2249 WHERE store_id = '201'`); err != nil {
		t.Fatal(err)
	}
	after, _ := w.export("2026-06-09")
	ds := finance.Diff(read(before), read(after))
	o, r, d := ds[0], ds[1], ds[2]
	if len(o.Added) != 1 || o.Added[0][0] != "O-40823" || len(o.Removed) != 1 || o.Removed[0][0] != "O-40822" || o.Unchanged != 1 {
		t.Fatalf("orders %+v", o)
	}
	if len(r.Added) != 1 || r.Added[0][0] != "R-40821" || len(r.Removed) != 0 {
		t.Fatalf("refunds %+v", r)
	}
	if len(d.Changed) != 1 || d.Changed[0].Key != "201" || d.Changed[0].Changed["gross_minor"] != [2]string{"1999", "2249"} {
		t.Fatalf("daily %+v", d)
	}
	// The older run still agrees with its own file: re-running never changes an old run.
	if p, err := finance.CheckFile(before, w.out); err != nil || len(p) != 0 {
		t.Fatalf("the first run after a re-run: %v %v", p, err)
	}
	if err := os.Remove(filepath.Join(w.out, before.Path)); err != nil {
		t.Fatal(err)
	}
	if p, _ := finance.CheckFile(before, w.out); len(p) != 1 {
		t.Fatalf("a run whose file is gone: %v", p)
	}
}
