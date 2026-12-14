package finance_test

// Export files read back, checked against their runs, compared and rendered, without a database.
// The files here are built the way Export writes them; the orders section's columns after
// gross_minor are finance's to agree (ADR 0011) and are left out, since nothing in this package
// reads them.

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"streamyard/internal/finance"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/money"
)

const sampleFile = `# streamyard finance export,2026-06-02
section,orders
order_id,store_id,placed_at,currency,gross_minor
O-40711,201,2026-06-01T22:15:00Z,EUR,1999
O-40712,212,2026-06-02T09:30:00Z,GBP,4500
O-40713,201,2026-06-02T18:02:11Z,EUR,350
section,refunds
refund_id,order_id,created_at,currency,amount_minor,reason_code
R-40711,O-40690,2026-06-02T08:00:00Z,EUR,999,DAMAGED
section,daily
store_id,day,currency,orders,gross_minor
201,2026-06-02,EUR,2,2349
212,2026-06-02,GBP,1,4500
`

func sha(s string) string {
	sum := sha256.Sum256([]byte(s))
	return hex.EncodeToString(sum[:])
}

// sampleRun is the run row Export would have written with sampleFile.
func sampleRun() *finance.Run {
	day, _ := eventtime.ParseDay("2026-06-02")
	return &finance.Run{
		RunID: 7, Day: day, Path: "2026-06-02/run-7.csv", SHA256: sha(sampleFile),
		OrderCount: 3, RefundCount: 1,
		OrdersGross: money.Totals{"EUR": 2349, "GBP": 4500},
		Refunds:     money.Totals{"EUR": 999},
		DailyGross:  money.Totals{"EUR": 2349, "GBP": 4500},
	}
}

func mustParse(t *testing.T, s string) *finance.File {
	t.Helper()
	f, err := finance.ParseFile([]byte(s))
	if err != nil {
		t.Fatal(err)
	}
	return f
}

func TestParseFile(t *testing.T) {
	f := mustParse(t, sampleFile)
	if f.Day != "2026-06-02" || f.SHA256 != sha(sampleFile) || f.Size != len(sampleFile) || len(f.Sections) != 3 {
		t.Fatalf("file %+v", f)
	}
	orders := f.Section("orders")
	if orders.Line != 2 || len(orders.Rows) != 3 || orders.Col("gross_minor") != 4 || orders.Col("coupon") != -1 {
		t.Fatalf("orders %+v", orders)
	}
	if v := orders.Value(orders.Rows[1], "store_id"); v != "212" {
		t.Errorf("Value: %q", v)
	}
	if v := orders.Value(orders.Rows[1], "no_such_column"); v != "" {
		t.Errorf("Value of a missing column: %q", v)
	}
	if f.Section("daily").Line != 10 || f.Section("notes") != nil {
		t.Errorf("sections %v", f.Sections)
	}
	for name, want := range map[string]money.Totals{
		"orders": {"EUR": 2349, "GBP": 4500}, "refunds": {"EUR": 999}, "daily": {"EUR": 2349, "GBP": 4500},
	} {
		got, err := f.Section(name).Totals()
		if err != nil || len(got) != len(want) {
			t.Fatalf("%s: %v %v", name, got, err)
		}
		for c, v := range want {
			if got[c] != v {
				t.Errorf("%s %s: %d, want %d", name, c, got[c], v)
			}
		}
	}
	recs := f.Section("refunds").Records()
	if len(recs) != 1 || recs[0]["reason_code"] != "DAMAGED" || recs[0]["order_id"] != "O-40690" {
		t.Errorf("records %v", recs)
	}
}

// A day with nothing to export still has its three sections, each with its header.
func TestParseAnEmptyDay(t *testing.T) {
	f := mustParse(t, "# streamyard finance export,2026-06-03\nsection,orders\norder_id,store_id,placed_at,currency,gross_minor\n"+
		"section,refunds\nrefund_id,order_id,created_at,currency,amount_minor,reason_code\nsection,daily\nstore_id,day,currency,orders,gross_minor\n")
	for _, s := range f.Sections {
		tot, err := s.Totals()
		if len(s.Rows) != 0 || err != nil || len(tot) != 0 {
			t.Errorf("%s: %d rows, totals %v %v", s.Name, len(s.Rows), tot, err)
		}
	}
	day, _ := eventtime.ParseDay("2026-06-03")
	run := &finance.Run{Day: day, SHA256: f.SHA256, OrdersGross: money.Totals{}, Refunds: money.Totals{}, DailyGross: money.Totals{}}
	if p := finance.Check(run, f); len(p) != 0 {
		t.Errorf("an empty day: %v", p)
	}
}

func TestParseFileRefusals(t *testing.T) {
	head := "# streamyard finance export,2026-06-02\n"
	for _, tc := range []struct{ name, data, want string }{
		{"empty", "", "not an export"},
		{"another csv", "order_id,store_id\nO-40711,201\n", "not an export"},
		{"title without day", "# streamyard finance export\n", "not an export"},
		{"row before section", head + "O-40711,201\n", "line 2: a record before the first section"},
		{"short row", head + "section,orders\norder_id,store_id,currency\nO-40711,201\n", "line 4: 2 fields in section orders, whose header has 3"},
		{"twice", head + "section,daily\na,b\nsection,daily\na,b\n", "line 4: section daily appears twice"},
		{"no header", head + "section,orders\nsection,refunds\nrefund_id\n", "section orders has no header"},
		{"bad quoting", head + "section,orders\norder_id\n\"O-4071\"1\n", "line 4"},
	} {
		_, err := finance.ParseFile([]byte(tc.data))
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%s: %v, want %q", tc.name, err, tc.want)
		}
	}
	if _, err := finance.ParseFile(nil); !errors.Is(err, finance.ErrNotAnExport) {
		t.Errorf("nil: %v", err)
	}
}

func TestTotalsRefusals(t *testing.T) {
	for _, tc := range []struct{ section, want string }{
		{"section,orders\norder_id,currency,gross_minor\nO-40711,EUR,19.99\n", "is not minor units"},
		{"section,orders\norder_id,currency,gross_minor\nO-40711,euro,1999\n", `currency "euro"`},
		{"section,orders\norder_id,gross_minor\nO-40711,1999\n", "lacks gross_minor or currency"},
		{"section,notes\nnote\nhello\n", "no amount column"},
	} {
		f := mustParse(t, "# streamyard finance export,2026-06-02\n"+tc.section)
		if _, err := f.Sections[0].Totals(); err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%q: %v, want %q", tc.section, err, tc.want)
		}
	}
}

func TestCheck(t *testing.T) {
	if p := finance.Check(sampleRun(), mustParse(t, sampleFile)); len(p) != 0 {
		t.Fatalf("a file and its own run: %v", p)
	}
	// The row says what the file held; a file that lost an order, or a run row of another day,
	// disagree on every count and total that moved, and on nothing else.
	edited := strings.Replace(sampleFile, "O-40713,201,2026-06-02T18:02:11Z,EUR,350\n", "", 1)
	got := finance.Check(sampleRun(), mustParse(t, edited))
	var lines []string
	for _, p := range got {
		lines = append(lines, p.String())
	}
	want := []string{
		"checksum: run says " + sha(sampleFile)[:12] + ", file has " + sha(edited)[:12],
		"orders: run says 3, file has 2",
		"orders total EUR: run says 23.49, file has 19.99",
	}
	if strings.Join(lines, "\n") != strings.Join(want, "\n") {
		t.Fatalf("problems:\n%s\nwant:\n%s", strings.Join(lines, "\n"), strings.Join(want, "\n"))
	}

	run := sampleRun()
	run.Day, _ = eventtime.ParseDay("2026-06-03")
	run.Refunds = money.Totals{"EUR": 999, "GBP": 0}
	run.RefundCount = 2
	var whats []string
	for _, p := range finance.Check(run, mustParse(t, sampleFile)) {
		whats = append(whats, p.What)
	}
	if strings.Join(whats, ",") != "day,refunds" {
		t.Errorf("another day's run: %v", whats)
	}

	noDaily := sampleFile[:strings.Index(sampleFile, "section,daily")]
	whats = nil
	for _, p := range finance.Check(sampleRun(), mustParse(t, noDaily)) {
		whats = append(whats, p.What)
	}
	if strings.Join(whats, ",") != "checksum,section daily missing" {
		t.Errorf("a file without its daily section: %v", whats)
	}
}

func TestCheckFile(t *testing.T) {
	dir := t.TempDir()
	run := sampleRun()
	p, err := finance.CheckFile(run, dir)
	if err != nil || len(p) != 1 || p[0].What != "file not in "+dir || p[0].Want != run.Path {
		t.Fatalf("no file: %v %v", p, err)
	}
	if err := os.MkdirAll(filepath.Join(dir, "2026-06-02"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, run.Path), []byte(sampleFile), 0o644); err != nil {
		t.Fatal(err)
	}
	if p, err := finance.CheckFile(run, dir); err != nil || len(p) != 0 {
		t.Fatalf("the file: %v %v", p, err)
	}
	if err := os.WriteFile(filepath.Join(dir, run.Path), []byte("not,an,export\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if p, err := finance.CheckFile(run, dir); err != nil || len(p) != 1 || !strings.Contains(p[0].What, "not an export") {
		t.Fatalf("not an export: %v %v", p, err)
	}
	run.Path = ""
	if p, _ := finance.CheckFile(run, dir); len(p) != 1 || !strings.Contains(p[0].What, "did not finish") {
		t.Fatalf("no path: %v", p)
	}
}

func TestDiff(t *testing.T) {
	old := mustParse(t, sampleFile)
	if ds := finance.Diff(old, old); len(ds) != 3 {
		t.Fatalf("sections %d", len(ds))
	} else {
		for _, d := range ds {
			if !d.Empty() {
				t.Errorf("%s: a file against itself: %+v", d.Section, d)
			}
		}
	}
	// A re-run: one order cancelled since (gone), one landed late (new), a daily total moved, a
	// refund with the same id twice in the new file, and a column added to the refunds section.
	newer := `# streamyard finance export,2026-06-02
section,orders
order_id,store_id,placed_at,currency,gross_minor
O-40711,201,2026-06-01T22:15:00Z,EUR,1999
O-40713,201,2026-06-02T18:02:11Z,EUR,350
O-40714,212,2026-06-02T20:45:00Z,GBP,1200
section,refunds
refund_id,order_id,created_at,currency,amount_minor,reason_code,channel
R-40711,O-40690,2026-06-02T08:00:00Z,EUR,999,DAMAGED,web
R-40711,O-40690,2026-06-02T08:00:00Z,EUR,999,DAMAGED,web
section,daily
store_id,day,currency,orders,gross_minor
201,2026-06-02,EUR,2,2349
212,2026-06-02,GBP,2,5700
`
	ds := finance.Diff(old, mustParse(t, newer))
	o, r, d := ds[0], ds[1], ds[2]
	if len(o.Added) != 1 || o.Added[0][0] != "O-40714" || len(o.Removed) != 1 || o.Removed[0][0] != "O-40712" ||
		len(o.Changed) != 0 || o.Unchanged != 2 {
		t.Fatalf("orders %+v", o)
	}
	if o.OldTotals["GBP"] != 4500 || o.NewTotals["GBP"] != 1200 {
		t.Errorf("orders totals %v -> %v", o.OldTotals, o.NewTotals)
	}
	if len(r.Added) != 1 || r.Added[0][0] != "R-40711" || r.Unchanged != 1 || strings.Join(r.OnlyNewColumns, ",") != "channel" {
		t.Fatalf("refunds %+v", r)
	}
	if len(d.Changed) != 1 || d.Changed[0].Key != "212" || d.Changed[0].Changed["gross_minor"] != [2]string{"4500", "5700"} ||
		d.Changed[0].Changed["orders"] != [2]string{"1", "2"} || len(d.Changed[0].Changed) != 2 {
		t.Fatalf("daily %+v", d)
	}

	var buf bytes.Buffer
	finance.WriteDiff(&buf, ds, 0)
	want := `orders: 1 added, 1 removed, 0 changed, 2 unchanged
  totals: EUR 23.49, GBP 45.00 -> EUR 23.49, GBP 12.00
  + O-40714,212,2026-06-02T20:45:00Z,GBP,1200
  - O-40712,212,2026-06-02T09:30:00Z,GBP,4500
refunds: 1 added, 0 removed, 0 changed, 1 unchanged
  columns only in the new file: channel
  totals: EUR 9.99 -> EUR 19.98
  + R-40711,O-40690,2026-06-02T08:00:00Z,EUR,999,DAMAGED,web
daily: 0 added, 0 removed, 1 changed, 1 unchanged
  totals: EUR 23.49, GBP 45.00 -> EUR 23.49, GBP 57.00
  ~ 212: gross_minor 4500 -> 5700; orders 1 -> 2
`
	if buf.String() != want {
		t.Fatalf("WriteDiff:\n%s\nwant:\n%s", buf.String(), want)
	}
	buf.Reset()
	finance.WriteDiff(&buf, finance.Diff(old, old), 0)
	if !strings.HasSuffix(buf.String(), "the files have the same rows\n") || !strings.HasPrefix(buf.String(), "orders: unchanged (3 rows)\n") {
		t.Fatalf("same files:\n%s", buf.String())
	}
}

func TestWriteDiffLimit(t *testing.T) {
	head := "# streamyard finance export,2026-06-02\nsection,daily\nstore_id,day,currency,orders,gross_minor\n"
	var rows strings.Builder
	for _, id := range []string{"901", "902", "903", "904", "905"} {
		rows.WriteString(id + ",2026-06-02,EUR,1,100\n")
	}
	var buf bytes.Buffer
	finance.WriteDiff(&buf, finance.Diff(mustParse(t, head), mustParse(t, head+rows.String())), 2)
	if !strings.Contains(buf.String(), "  + 902,") || strings.Contains(buf.String(), "  + 903,") ||
		!strings.Contains(buf.String(), "  + ... 3 more\n") {
		t.Fatalf("limited:\n%s", buf.String())
	}
}

func TestRenderFile(t *testing.T) {
	f := mustParse(t, sampleFile)
	var buf bytes.Buffer
	if err := finance.RenderFile(&buf, "csv", f, []byte(sampleFile)); err != nil || buf.String() != sampleFile {
		t.Fatalf("csv is the file as it is: %v", err)
	}

	buf.Reset()
	if err := finance.RenderFile(&buf, "json", f, nil); err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Day          string                         `json:"day"`
		SHA256       string                         `json:"sha256"`
		SectionOrder []string                       `json:"section_order"`
		Sections     map[string][]map[string]string `json:"sections"`
	}
	if err := json.Unmarshal(buf.Bytes(), &doc); err != nil {
		t.Fatal(err)
	}
	if doc.Day != "2026-06-02" || doc.SHA256 != sha(sampleFile) || strings.Join(doc.SectionOrder, ",") != "orders,refunds,daily" ||
		len(doc.Sections["orders"]) != 3 || doc.Sections["daily"][1]["gross_minor"] != "4500" {
		t.Fatalf("json %s", buf.String())
	}

	buf.Reset()
	if err := finance.RenderFile(&buf, "jsonl", f, nil); err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) != 6 || !strings.Contains(lines[3], `"section":"refunds"`) || !strings.Contains(lines[3], `"refund_id":"R-40711"`) {
		t.Fatalf("jsonl %s", buf.String())
	}

	buf.Reset()
	if err := finance.RenderFile(&buf, "summary", f, nil); err != nil {
		t.Fatal(err)
	}
	want := "export of 2026-06-02, " + itoa(len(sampleFile)) + " bytes, sha256 " + sha(sampleFile) + "\n" +
		"  orders        3 rows  EUR 23.49, GBP 45.00\n" +
		"  refunds       1 rows  EUR 9.99\n" +
		"  daily         2 rows  EUR 23.49, GBP 45.00\n"
	if buf.String() != want {
		t.Fatalf("summary:\n%s\nwant:\n%s", buf.String(), want)
	}
	if err := finance.RenderFile(&buf, "xlsx", f, nil); err == nil || !strings.Contains(err.Error(), "csv, json, jsonl, summary") {
		t.Fatalf("an unknown format: %v", err)
	}
}

func itoa(n int) string {
	b, _ := json.Marshal(n)
	return string(b)
}
