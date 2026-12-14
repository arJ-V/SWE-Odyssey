package deploy

// Migrations as deploy reads them (ADR 0005, C4): file names, numbering, the sum file that pins
// every migration's bytes, and the repository's own migrations against its sum. Applying them is
// in deploy_integration_test.go.

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

const testRepoRoot = "../.."

func writeFiles(t *testing.T, root string, files map[string]string) {
	t.Helper()
	for rel, body := range files {
		p := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

// The repository's migrations are numbered from 0001 without a gap, and db/migrations.sum lists
// exactly them with their current checksums: an edited or unsummed migration fails here before
// it fails a deploy.
func TestTheRepositorysMigrationsMatchTheirSum(t *testing.T) {
	ms, err := LoadMigrations(testRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	if len(ms) == 0 {
		t.Fatal("no migrations")
	}
	for i, m := range ms {
		n, err := strconv.Atoi(m.Name[:4])
		if err != nil || n != i+1 {
			t.Errorf("%s is migration %d of the directory: numbers run from 0001 without gaps", m.Name, i+1)
		}
		if m.Path != filepath.Join(MigrationsDir, m.Name) {
			t.Errorf("%s: path %s", m.Name, m.Path)
		}
		sum := sha256.Sum256([]byte(m.SQL))
		if m.Checksum != hex.EncodeToString(sum[:]) {
			t.Errorf("%s: checksum is not the sha256 of its SQL", m.Name)
		}
	}
	sum, err := ReadSum(testRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	if len(sum) != len(ms) {
		t.Errorf("%s lists %d migrations, the directory has %d", SumPath, len(sum), len(ms))
	}
	for _, m := range ms {
		if got, ok := sum[m.Name]; !ok {
			t.Errorf("%s is not in %s (streamctl db sum)", m.Name, SumPath)
		} else if got != m.Checksum {
			t.Errorf("%s does not match %s: it was edited after it was summed", m.Name, SumPath)
		}
	}
}

// What `streamctl db sum` writes for the repository is what it holds: running it is a no-op.
func TestWriteSumOfTheRepositoryIsANoOp(t *testing.T) {
	root := t.TempDir()
	ms, err := LoadMigrations(testRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	files := map[string]string{}
	for _, m := range ms {
		files[m.Path] = m.SQL
	}
	writeFiles(t, root, files)
	if err := WriteSum(root); err != nil {
		t.Fatal(err)
	}
	got, err := os.ReadFile(filepath.Join(root, SumPath))
	if err != nil {
		t.Fatal(err)
	}
	want, err := os.ReadFile(filepath.Join(testRepoRoot, SumPath))
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got, want) {
		t.Fatalf("db sum would rewrite %s:\n%s\nwant\n%s", SumPath, got, want)
	}
}

func TestLoadMigrationsOrdersByNumber(t *testing.T) {
	root := t.TempDir()
	writeFiles(t, root, map[string]string{
		"db/migrations/0003_orders_index.sql": "CREATE INDEX x ON orders (store_id);\n",
		"db/migrations/0001_reference.sql":    "CREATE TABLE currencies (code char(3) PRIMARY KEY);\n",
		"db/migrations/0002_orders.sql":       "CREATE TABLE orders (order_id text PRIMARY KEY);\n",
		"db/migrations/README.md":             "Migrations change schema only.\n",
		"db/migrations/notes/0004_draft.sql":  "-- a draft in a directory is not a migration\n",
	})
	ms, err := LoadMigrations(root)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, m := range ms {
		names = append(names, m.Name)
	}
	if strings.Join(names, ",") != "0001_reference.sql,0002_orders.sql,0003_orders_index.sql" {
		t.Fatalf("migrations %v", names)
	}
}

func TestLoadMigrationsRefusals(t *testing.T) {
	for _, tc := range []struct {
		files map[string]string
		want  string
	}{
		{map[string]string{"db/migrations/31_orders_promotions.sql": ""}, "a migration is NNNN_<name>.sql"},
		{map[string]string{"db/migrations/0031-orders-promotions.sql": ""}, "a migration is NNNN_<name>.sql"},
		{map[string]string{"db/migrations/0031_Orders.sql": ""}, "a migration is NNNN_<name>.sql"},
		{map[string]string{"db/migrations/0031_.sql": ""}, "a migration is NNNN_<name>.sql"},
		{map[string]string{
			"db/migrations/0031_orders_promotions.sql": "",
			"db/migrations/0031_orders_gift_wrap.sql":  "",
		}, "have the same number"},
	} {
		root := t.TempDir()
		writeFiles(t, root, tc.files)
		_, err := LoadMigrations(root)
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%v: %v, want %q", tc.files, err, tc.want)
		}
	}
	if _, err := LoadMigrations(t.TempDir()); err == nil {
		t.Error("a repository without db/migrations loaded")
	}
}

func TestReadSumSkipsCommentsAndBlankLines(t *testing.T) {
	root := t.TempDir()
	writeFiles(t, root, map[string]string{SumPath: "# sha256 of every migration\n\n0001_a.sql abc\n  0002_b.sql   def  \nnot a line\n0003_c.sql x y\n"})
	sum, err := ReadSum(root)
	if err != nil {
		t.Fatal(err)
	}
	if len(sum) != 2 || sum["0001_a.sql"] != "abc" || sum["0002_b.sql"] != "def" {
		t.Fatalf("sum %v", sum)
	}
}

func TestWriteSumThenReadSum(t *testing.T) {
	root := t.TempDir()
	writeFiles(t, root, map[string]string{
		"db/migrations/0001_a.sql": "CREATE TABLE a (id int);\n",
		"db/migrations/0002_b.sql": "CREATE TABLE b (id int);\n",
	})
	if err := WriteSum(root); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(filepath.Join(root, SumPath))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(string(data), "# ") {
		t.Errorf("the sum file starts with %q, want its comment", strings.SplitN(string(data), "\n", 2)[0])
	}
	sum, err := ReadSum(root)
	if err != nil {
		t.Fatal(err)
	}
	ms, _ := LoadMigrations(root)
	for _, m := range ms {
		if sum[m.Name] != m.Checksum {
			t.Errorf("%s: %s, want %s", m.Name, sum[m.Name], m.Checksum)
		}
	}
	// Editing a migration changes only its own line.
	writeFiles(t, root, map[string]string{"db/migrations/0002_b.sql": "CREATE TABLE b (id bigint);\n"})
	if err := WriteSum(root); err != nil {
		t.Fatal(err)
	}
	after, _ := ReadSum(root)
	if after["0001_a.sql"] != sum["0001_a.sql"] || after["0002_b.sql"] == sum["0002_b.sql"] {
		t.Fatalf("before %v, after %v", sum, after)
	}
}

func TestRunRefusesAnUnknownComponent(t *testing.T) {
	var out bytes.Buffer
	e := &Env{Root: t.TempDir(), Out: &out}
	err := e.Run(context.Background(), []string{"migrations"})
	if err == nil {
		t.Fatal("ran an unknown component")
	}
	for _, want := range []string{`unknown component "migrations"`, strings.Join(Components, ", ")} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("%q, want it to say %q", err, want)
		}
	}
	if out.Len() != 0 {
		t.Errorf("output %q", out.String())
	}
}

// --all runs schemas before topics (a topic's subject must exist before anything produces to it),
// migrations before seed and ops (ops steps write rows into migrated tables), and build last.
func TestComponentsOrder(t *testing.T) {
	if got := strings.Join(Components, " "); got != "schemas topics migrate seed ops build" {
		t.Fatalf("components %s", got)
	}
}

// Deploy prefixes every line of what the registry check and the build print, once.
func TestPrefixedWriter(t *testing.T) {
	var out bytes.Buffer
	w := prefixed{&out, "deploy: "}
	fmt.Fprint(w, "check-schemas: orders.v2-value v4 registered\ncheck-schemas: refunds.v1-value up to date\n")
	fmt.Fprint(w, "deploy: already prefixed\n")
	fmt.Fprint(w, "no newline")
	want := "deploy: check-schemas: orders.v2-value v4 registered\ndeploy: check-schemas: refunds.v1-value up to date\n" +
		"deploy: already prefixed\ndeploy: no newline\n"
	if out.String() != want {
		t.Fatalf("got\n%s\nwant\n%s", out.String(), want)
	}
	n, err := w.Write([]byte("abc\n"))
	if n != 4 || err != nil {
		t.Fatalf("Write returned %d, %v; want the input's length", n, err)
	}
}
