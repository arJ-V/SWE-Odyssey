package streamctl

// dev/fixtures (its README): every file encodes with the schema version its name gives, decodes
// with the generated reader, and is what the README says it is.

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"testing"

	avropayments "streamyard/gen/avro/payments"
	avrorefunds "streamyard/gen/avro/refunds"
	"streamyard/internal/payments"
	"streamyard/pkg/codec"
	"streamyard/pkg/topics"
)

var fixtureName = regexp.MustCompile(`^v([0-9]+)-([a-z0-9-]+)\.jsonl$`)

type fixtureFile struct {
	topic, subject, path, name string
	version                    int
	values                     []map[string]any
}

// fixtureFiles reads every fixture as `streamctl produce` reads its input.
func fixtureFiles(t *testing.T) []fixtureFile {
	t.Helper()
	cat, err := topics.Load(scRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	dir := filepath.Join(scRepoRoot, "dev", "fixtures")
	paths, err := filepath.Glob(filepath.Join(dir, "*", "*"))
	if err != nil {
		t.Fatal(err)
	}
	var out []fixtureFile
	for _, p := range paths {
		topic := filepath.Base(filepath.Dir(p))
		m := fixtureName.FindStringSubmatch(filepath.Base(p))
		if m == nil {
			t.Errorf("%s: a fixture is <topic>/v<N>-<case>.jsonl", p)
			continue
		}
		spec, ok := cat.Lookup(topic)
		if !ok || spec.ValueSubject == "" {
			t.Errorf("%s: %s is not an Avro topic of topics.yaml", p, topic)
			continue
		}
		v, _ := strconv.Atoi(m[1])
		f := fixtureFile{topic: topic, subject: spec.ValueSubject, path: p, name: m[2], version: v}
		data, err := os.ReadFile(p)
		if err != nil {
			t.Fatal(err)
		}
		dec := json.NewDecoder(strings.NewReader(string(data)))
		dec.UseNumber()
		for dec.More() {
			var x map[string]any
			if err := dec.Decode(&x); err != nil {
				t.Fatalf("%s: %v", p, err)
			}
			f.values = append(f.values, x)
		}
		if len(f.values) == 0 {
			t.Errorf("%s: no records", p)
		}
		out = append(out, f)
	}
	if len(out) == 0 {
		t.Fatal("no fixtures")
	}
	return out
}

// encode writes each value with the file's writer version under a test id, as produce does.
func (f fixtureFile) encode(t *testing.T) (map[int]string, [][]byte) {
	t.Helper()
	schema := scSchemaFile(t, f.subject, f.version)
	id := 900 + f.version
	parsed := scParse(t, schema)
	var out [][]byte
	for i, v := range f.values {
		datum, err := toAvro(parsed, v)
		if err != nil {
			t.Fatalf("%s record %d: %v", f.path, i+1, err)
		}
		b, err := codec.EncodeGeneric(id, schema, datum)
		if err != nil {
			t.Fatalf("%s record %d: %v", f.path, i+1, err)
		}
		out = append(out, b)
	}
	return map[int]string{id: schema}, out
}

func decodeAll[T any](t *testing.T, f fixtureFile, readerSchema string) []T {
	t.Helper()
	schemas, values := f.encode(t)
	r, err := codec.NewReader[T](readerSchema, codec.NewWriters(scSource(schemas)))
	if err != nil {
		t.Fatal(err)
	}
	var out []T
	for i, v := range values {
		x, _, err := r.Decode(context.Background(), v)
		if err != nil {
			t.Fatalf("%s record %d does not decode with the generated reader: %v", f.path, i+1, err)
		}
		out = append(out, x)
	}
	return out
}

// devStores reads the stores db/seed/dev.sql adds and their currencies.
func devStores(t *testing.T) map[string]string {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(scRepoRoot, "db", "seed", "dev.sql"))
	if err != nil {
		t.Fatal(err)
	}
	section := string(data)
	if i := strings.Index(section, "INSERT INTO stores"); i >= 0 {
		section = section[i:]
		section = section[:strings.Index(section, ";")]
	}
	out := map[string]string{}
	row := regexp.MustCompile(`\('([0-9]+)', '[^']*', '[^']*', '[A-Z]{2}', '[^']*', '([A-Z]{3})'`)
	for _, m := range row.FindAllStringSubmatch(section, -1) {
		out[m[1]] = m[2]
	}
	if len(out) == 0 {
		t.Fatal("no stores in db/seed/dev.sql")
	}
	return out
}

// referenceCodes reads the codes of one table of db/seed/reference.sql.
func referenceCodes(t *testing.T, table string) map[string]bool {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(scRepoRoot, "db", "seed", "reference.sql"))
	if err != nil {
		t.Fatal(err)
	}
	s := string(data)
	i := strings.Index(s, "INSERT INTO "+table)
	if i < 0 {
		t.Fatalf("no %s in db/seed/reference.sql", table)
	}
	s = s[i:]
	s = s[:strings.Index(s, "ON CONFLICT")]
	out := map[string]bool{}
	for _, m := range regexp.MustCompile(`\(\s*'([A-Z_]+)'`).FindAllStringSubmatch(s, -1) {
		out[m[1]] = true
	}
	return out
}

func TestEveryFixtureEncodesAndDecodes(t *testing.T) {
	for _, f := range fixtureFiles(t) {
		schemas, values := f.encode(t)
		for i, v := range values {
			if _, _, err := codec.DecodeWithWriter(context.Background(), codec.NewWriters(scSource(schemas)), v); err != nil {
				t.Errorf("%s record %d: %v", f.path, i+1, err)
			}
		}
	}
}

func TestFixtureIdsAreDevelopmentIds(t *testing.T) {
	seen := map[string]string{}
	pattern := map[string]*regexp.Regexp{
		"order_id": regexp.MustCompile(`^DEV-O-400[0-9]{2}$`), "payment_id": regexp.MustCompile(`^DEV-P-400[0-9]{2}$`),
		"refund_id": regexp.MustCompile(`^DEV-R-400[0-9]{2}$`),
	}
	for _, f := range fixtureFiles(t) {
		for i, v := range f.values {
			for field, re := range pattern {
				id, ok := v[field].(string)
				if !ok || (id == "" && field == "order_id" && f.name == "invalid") {
					continue
				}
				if !re.MatchString(id) {
					t.Errorf("%s record %d: %s %q is not a development id", f.path, i+1, field, id)
				}
			}
			if f.topic == "orders.v2" {
				id := v["order_id"].(string)
				if prev, dup := seen[id]; dup {
					t.Errorf("%s: order %s is also in %s", f.path, id, prev)
				}
				seen[id] = f.path
			}
		}
	}
}

func ordersFixtures(t *testing.T) map[string][]map[string]any {
	out := map[string][]map[string]any{}
	for _, f := range fixtureFiles(t) {
		if f.topic == "orders.v2" {
			out[f.name] = append(out[f.name], f.values...)
		}
	}
	return out
}

// The fixture orders that should land are at a development store in its currency, and each total
// is the sum of its lines; each invalid one breaks exactly one of those rules.
func TestOrderFixtures(t *testing.T) {
	stores := devStores(t)
	problems := func(v map[string]any) []string {
		var out []string
		cur, known := stores[v["store_id"].(string)]
		if !known {
			out = append(out, "unknown store")
		} else if v["currency"] != cur {
			out = append(out, "currency")
		}
		lines, _ := v["lines"].([]any)
		if len(lines) == 0 {
			out = append(out, "no lines")
		}
		var sum int64
		for _, l := range lines {
			lm := l.(map[string]any)
			qty, _ := lm["qty"].(json.Number).Int64()
			total, _ := lm["line_total_minor"].(json.Number).Int64()
			if qty <= 0 {
				out = append(out, "quantity")
			}
			sum += total
		}
		if total, _ := v["total_minor"].(json.Number).Int64(); len(lines) > 0 && total != sum {
			out = append(out, "total")
		}
		return out
	}
	byCase := ordersFixtures(t)
	if len(byCase["invalid"]) == 0 || len(byCase["placed"]) == 0 {
		t.Fatalf("fixture cases %v", byCase)
	}
	for name, values := range byCase {
		for _, v := range values {
			p := problems(v)
			switch {
			case name == "invalid" && len(p) != 1:
				t.Errorf("%s (%s): %v, want exactly one broken rule", v["order_id"], name, p)
			case name != "invalid" && len(p) != 0:
				t.Errorf("%s (%s): %v", v["order_id"], name, p)
			}
		}
	}
	var broken []string
	for _, v := range byCase["invalid"] {
		broken = append(broken, problems(v)...)
	}
	sort.Strings(broken)
	if strings.Join(broken, ",") != "currency,no lines,quantity,total,unknown store" {
		t.Errorf("the invalid orders break %v, want one of each rule", broken)
	}
}

// Every channel and device type of the contract appears among the orders that should land.
func TestOrderFixturesCoverTheContract(t *testing.T) {
	channels, devices := map[string]bool{}, map[string]bool{}
	for _, v := range ordersFixtures(t)["placed"] {
		channels[v["fulfilment"].(string)] = true
		if src, ok := v["source"].(map[string]any); ok {
			devices[src["device_type"].(string)] = true
		}
	}
	for _, want := range []string{"HOME_DELIVERY", "STORE_PICKUP", "LOCKER", "OTHER"} {
		if !channels[want] {
			t.Errorf("no placed fixture with fulfilment %s", want)
		}
	}
	for _, want := range []string{"TILL", "KIOSK", "WEB", "APP"} {
		if !devices[want] {
			t.Errorf("no placed fixture from a %s", want)
		}
	}
}

func TestPaymentFixtures(t *testing.T) {
	currencies := referenceCodes(t, "currencies")
	orderIDs := map[string]bool{}
	for name, values := range ordersFixtures(t) {
		if name != "invalid" {
			for _, v := range values {
				orderIDs[v["order_id"].(string)] = true
			}
		}
	}
	latest := map[string]avropayments.Payment{}
	for _, f := range fixtureFiles(t) {
		if f.topic != "payments.v1" {
			continue
		}
		for _, p := range decodeAll[avropayments.Payment](t, f, avropayments.Schema) {
			err := payments.Validate(p, currencies)
			if f.name == "invalid" {
				if err == nil {
					t.Errorf("%s: %s passes validation", f.path, p.PaymentID)
				}
				continue
			}
			if err != nil {
				t.Errorf("%s: %s: %v", f.path, p.PaymentID, err)
			}
			if !orderIDs[p.OrderID] {
				t.Errorf("%s: %s pays %s, which no fixture order places", f.path, p.PaymentID, p.OrderID)
			}
			if prev, ok := latest[p.PaymentID]; !ok || !p.OccurredAt.Before(prev.OccurredAt) {
				latest[p.PaymentID] = p
			}
		}
	}
	// What the README says the table ends with.
	for id, want := range map[string]avropayments.PaymentStatus{"DEV-P-40002": "CAPTURED", "DEV-P-40003": "CAPTURED", "DEV-P-40004": "DECLINED",
		"DEV-P-40041": "CAPTURED", "DEV-P-40006": "VOIDED", "DEV-P-40007": "CAPTURED"} {
		if latest[id].Status != want {
			t.Errorf("%s ends %s, want %s", id, latest[id].Status, want)
		}
	}
	if p := latest["DEV-P-40007"]; p.ThreeDS || p.PSPReference != nil {
		t.Errorf("a v1 payment decodes with the defaults: %+v", p)
	}
}

func TestRefundFixtures(t *testing.T) {
	reasons := referenceCodes(t, "reason_codes")
	currencies := referenceCodes(t, "currencies")
	orderIDs := map[string]bool{}
	for _, v := range ordersFixtures(t)["placed"] {
		orderIDs[v["order_id"].(string)] = true
	}
	seen := map[string]bool{}
	for _, f := range fixtureFiles(t) {
		if f.topic != "refunds.v1" {
			continue
		}
		for _, r := range decodeAll[avrorefunds.Refund](t, f, avrorefunds.Schema) {
			if !reasons[r.ReasonCode] {
				t.Errorf("%s: %s has reason %s, not in db/seed/reference.sql", f.path, r.RefundID, r.ReasonCode)
			}
			if !currencies[r.Currency] || !orderIDs[r.OrderID] || r.AmountMinor <= 0 {
				t.Errorf("%s: %+v", f.path, r)
			}
			if seen[r.RefundID] {
				t.Errorf("%s: %s twice", f.path, r.RefundID)
			}
			seen[r.RefundID] = true
		}
	}
	if len(seen) == 0 {
		t.Fatal("no refund fixtures")
	}
}

// The README's table names every fixture file, and every file it names exists.
func TestTheFixturesReadmeListsEveryFile(t *testing.T) {
	data, err := os.ReadFile(filepath.Join(scRepoRoot, "dev", "fixtures", "README.md"))
	if err != nil {
		t.Fatal(err)
	}
	readme := string(data)
	files := fixtureFiles(t)
	for _, f := range files {
		rel := fmt.Sprintf("`%s/%s`", f.topic, filepath.Base(f.path))
		if !strings.Contains(readme, rel) {
			t.Errorf("README.md does not describe %s", rel)
		}
	}
	for _, m := range regexp.MustCompile("`([a-z0-9.]+/v[0-9]+-[a-z0-9-]+\\.jsonl)`").FindAllStringSubmatch(readme, -1) {
		if _, err := os.Stat(filepath.Join(scRepoRoot, "dev", "fixtures", m[1])); err != nil {
			t.Errorf("README.md names %s, which does not exist", m[1])
		}
	}
}
