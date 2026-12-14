package topics_test

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"streamyard/pkg/topics"
)

// Names and namespaces (ADR 0006): every name goes through this package, so SY_NAMESPACE=sbx1
// runs the same code against sbx1.<topic>, sbx1.<group> and sbx1.dlq.<group>. The catalog and
// the process list are read from topics/topics.yaml and deploy/services.yaml; testdata/catalog
// is a small repository of both.

const catalog = "testdata/catalog"

func TestNamesWithoutANamespace(t *testing.T) {
	t.Setenv("SY_NAMESPACE", "")
	if topics.Namespace() != "" {
		t.Fatalf("Namespace() = %q", topics.Namespace())
	}
	cases := []struct{ got, want string }{
		{topics.Topic("orders.v2"), "orders.v2"},
		{topics.Group("orders-sink"), "orders-sink"},
		{topics.DLQ("orders-sink"), "dlq.orders-sink"},
		{topics.Subject("orders.v2-value"), "orders.v2-value"},
		{topics.Strip("orders.v2"), "orders.v2"},
	}
	for _, c := range cases {
		if c.got != c.want {
			t.Errorf("got %q, want %q", c.got, c.want)
		}
	}
}

func TestNamesInANamespace(t *testing.T) {
	t.Setenv("SY_NAMESPACE", "sbx1")
	cases := []struct{ got, want string }{
		{topics.Topic("orders.v2"), "sbx1.orders.v2"},
		{topics.Group("orders-sink"), "sbx1.orders-sink"},
		{topics.DLQ("orders-sink"), "sbx1.dlq.orders-sink"},
		{topics.Subject("orders.v2-value"), "sbx1.orders.v2-value"},
		{topics.Strip("sbx1.orders.v2"), "orders.v2"},
		{topics.Strip("sbx1.dlq.orders-sink"), "dlq.orders-sink"},
		{topics.Strip("orders.v2"), "orders.v2"},             // not in the namespace: unchanged
		{topics.Strip("sbx10.orders.v2"), "sbx10.orders.v2"}, // another namespace: unchanged
	}
	for _, c := range cases {
		if c.got != c.want {
			t.Errorf("got %q, want %q", c.got, c.want)
		}
	}
}

func TestNamespaceIsTrimmed(t *testing.T) {
	for in, want := range map[string]string{
		"sbx2":    "sbx2",
		"sbx2.":   "sbx2",
		" sbx2 ":  "sbx2",
		".sbx2.":  "sbx2",
		"  ":      "",
		".":       "",
		"team.a.": "team.a",
	} {
		t.Setenv("SY_NAMESPACE", in)
		if got := topics.Namespace(); got != want {
			t.Errorf("SY_NAMESPACE=%q: Namespace() = %q, want %q", in, got, want)
		}
	}
	t.Setenv("SY_NAMESPACE", "sbx2.")
	if got := topics.Topic("payments.v1"); got != "sbx2.payments.v1" {
		t.Errorf("Topic in namespace %q = %q", "sbx2.", got)
	}
}

func TestDeadLetterTopicNames(t *testing.T) {
	for _, ns := range []string{"", "sbx3"} {
		t.Setenv("SY_NAMESPACE", ns)
		dl := topics.DLQ("payments-sink")
		if !topics.IsDLQ(dl) {
			t.Errorf("ns %q: IsDLQ(%q) = false", ns, dl)
		}
		if got := topics.GroupOfDLQ(dl); got != "payments-sink" {
			t.Errorf("ns %q: GroupOfDLQ(%q) = %q", ns, dl, got)
		}
		if topics.IsDLQ(topics.Topic("payments.v1")) {
			t.Errorf("ns %q: IsDLQ(payments.v1) = true", ns)
		}
		if !strings.HasPrefix(topics.Strip(dl), topics.DLQPrefix) {
			t.Errorf("ns %q: %q does not start with %q once stripped", ns, dl, topics.DLQPrefix)
		}
	}
}

func TestLoadCatalog(t *testing.T) {
	c, err := topics.Load(catalog)
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(c.Names(), " "); got != "footfall.v1 prices.state prices.v1" {
		t.Errorf("Names() = %s, want sorted", got)
	}
	p, ok := c.Lookup("prices.v1")
	if !ok || p.Partitions != 6 || p.Key != "store_id" || p.ValueSubject != "prices.v1-value" || p.Owner != "streaming-data" {
		t.Errorf("Lookup(prices.v1) = %+v, %v", p, ok)
	}
	if !p.IsManaged() {
		t.Error("a topic without managed: is managed by deploy")
	}
	f, _ := c.Lookup("footfall.v1")
	if f.IsManaged() || f.Owner != "store-analytics" {
		t.Errorf("footfall.v1: managed %v owner %q; want another team's topic", f.IsManaged(), f.Owner)
	}
	if _, ok := c.Lookup("prices.json"); ok {
		t.Error("a retired topic is found by Lookup")
	}
	if !c.IsRetired("prices.json") || c.IsRetired("prices.v1") {
		t.Error("IsRetired")
	}
}

func TestEffectiveConfigsLayerTheTopicsOverTheDefaults(t *testing.T) {
	c, err := topics.Load(catalog)
	if err != nil {
		t.Fatal(err)
	}
	state, _ := c.Lookup("prices.state")
	got := c.EffectiveConfigs(state)
	want := map[string]string{"retention.ms": "604800000", "segment.ms": "2592000000", "cleanup.policy": "compact"}
	if len(got) != len(want) {
		t.Errorf("EffectiveConfigs = %v, want %v", got, want)
	}
	for k, v := range want {
		if got[k] != v {
			t.Errorf("%s = %q, want %q", k, got[k], v)
		}
	}
	plain, _ := c.Lookup("prices.v1")
	if got := c.EffectiveConfigs(plain); got["retention.ms"] != "-1" || len(got) != 2 {
		t.Errorf("EffectiveConfigs(prices.v1) = %v, want the defaults", got)
	}
	// The result is a copy: changing it changes nothing in the catalog.
	got["retention.ms"] = "1"
	if again := c.EffectiveConfigs(state); again["retention.ms"] != "604800000" {
		t.Error("EffectiveConfigs returned the catalog's own map")
	}
}

func writeFile(t *testing.T, root, rel, body string) {
	t.Helper()
	path := filepath.Join(root, rel)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestLoadCatalogRefusals(t *testing.T) {
	cases := map[string]string{
		"no name":              "topics:\n  - partitions: 3\n",
		"no partitions":        "topics:\n  - name: a.v1\n",
		"zero partitions":      "topics:\n  - name: a.v1\n    partitions: 0\n",
		"declared twice":       "topics:\n  - name: a.v1\n    partitions: 1\n  - name: a.v1\n    partitions: 2\n",
		"unmanaged no owner":   "topics:\n  - name: a.v1\n    partitions: 1\n    managed: false\n",
		"declared and retired": "topics:\n  - name: a.v1\n    partitions: 1\nretired:\n  - name: a.v1\n    retired: \"2026-01\"\n",
		"not yaml":             "topics: [\n",
	}
	for name, body := range cases {
		root := t.TempDir()
		writeFile(t, root, topics.Path, body)
		if _, err := topics.Load(root); err == nil {
			t.Errorf("%s: Load = nil error", name)
		} else if name != "not yaml" && !strings.HasPrefix(err.Error(), topics.Path) {
			t.Errorf("%s: error %q does not name %s", name, err, topics.Path)
		}
	}
	if _, err := topics.Load(t.TempDir()); err == nil {
		t.Error("Load of a tree without the catalog = nil error")
	}
}

func TestLoadServices(t *testing.T) {
	s, err := topics.LoadServices(catalog)
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(s.Groups(), " "); got != "audit-test price-state prices-sink" {
		t.Errorf("Groups() = %s, want every group, sorted", got)
	}
	p, ok := s.Lookup("sy-prices")
	if !ok || p.Group != "prices-sink" || !p.DLQ || p.Replicas != 2 || p.Env["SY_METRICS_ADDR"] != ":9102" {
		t.Errorf("Lookup(sy-prices) = %+v", p)
	}
	st, _ := s.Lookup("sy-price-state")
	if st.Replicas != 1 {
		t.Errorf("replicas default to 1, got %d", st.Replicas)
	}
	a, _ := s.Lookup("sy-audit-test")
	if a.TopicsFrom != "deploy/dlq.yaml" || len(a.Topics) != 0 {
		t.Errorf("topics_from: %+v", a)
	}
	if _, ok := s.Lookup("sy-nothing"); ok {
		t.Error("Lookup of an unknown service succeeded")
	}
}

func TestLoadServicesRefusals(t *testing.T) {
	cases := map[string]string{
		"no name":         "services:\n  - cmd: sy-a\n",
		"no cmd":          "services:\n  - name: sy-a\n",
		"declared twice":  "services:\n  - name: sy-a\n    cmd: sy-a\n  - name: sy-a\n    cmd: sy-b\n",
		"shared group":    "services:\n  - name: sy-a\n    cmd: sy-a\n    group: g\n    topics: [t]\n  - name: sy-b\n    cmd: sy-b\n    group: g\n    topics: [t]\n",
		"group no topics": "services:\n  - name: sy-a\n    cmd: sy-a\n    group: g\n",
	}
	for name, body := range cases {
		root := t.TempDir()
		writeFile(t, root, topics.ServicesPath, body)
		if _, err := topics.LoadServices(root); err == nil {
			t.Errorf("%s: LoadServices = nil error", name)
		}
	}
}

func TestServiceReadsTheRepositoryAtSYRepo(t *testing.T) {
	t.Setenv("SY_REPO", catalog)
	if topics.Root() != catalog {
		t.Fatalf("Root() = %q with SY_REPO set", topics.Root())
	}
	svc, err := topics.Service("sy-prices")
	if err != nil || svc.Cmd != "sy-prices" {
		t.Fatalf("Service(sy-prices) = %+v, %v", svc, err)
	}
	if _, err := topics.Service("sy-missing"); err == nil || !strings.Contains(err.Error(), "no service sy-missing") {
		t.Errorf("Service(sy-missing) = %v", err)
	}
	t.Setenv("SY_REPO", "")
	if topics.Root() != "." {
		t.Errorf("Root() without SY_REPO = %q, want .", topics.Root())
	}
}

// The repository's own catalog and process list load, and every topic a service consumes is
// declared (or is a dead-letter topic, which deploy/dlq.yaml declares).
func TestTheRepositorysCatalogAndServices(t *testing.T) {
	root := filepath.Join("..", "..")
	c, err := topics.Load(root)
	if err != nil {
		t.Fatal(err)
	}
	s, err := topics.LoadServices(root)
	if err != nil {
		t.Fatal(err)
	}
	for _, svc := range s.Services {
		for _, name := range svc.Topics {
			if _, ok := c.Lookup(name); !ok && !strings.HasPrefix(name, topics.DLQPrefix) {
				t.Errorf("%s consumes %s, which %s does not declare", svc.Name, name, topics.Path)
			}
			if c.IsRetired(name) {
				t.Errorf("%s consumes %s, which is retired", svc.Name, name)
			}
		}
	}
}
