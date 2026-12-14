package streamctl

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/hamba/avro/v2"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/internal/finance"
	"streamyard/internal/sandbox"
	"streamyard/pkg/codec"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/ledger"
	"streamyard/pkg/pg"
	"streamyard/pkg/registry"
	"streamyard/pkg/stores"
	"streamyard/pkg/topics"
)

func init() {
	register("sandbox", "sandbox create | drop N | list (ADR 0006)", runSandbox)
	register("ops", "ops list: the ledger, applied and pending", runOps)
	register("produce", "produce [--namespace NS] TOPIC --schema-version N JSON|@FILE (development only)", runProduce)
	register("stores", "stores list", runStores)
	register("warehouses", "warehouses list", runWarehouses)
	register("finance", "finance export --day D", runFinance)
	register("dev", "dev seed: development fixtures into the current sandbox", runDev)
}

func runSandbox(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("sandbox"), args)
	if err != nil {
		return err
	}
	if len(pos) == 0 {
		return usage("usage: streamctl sandbox create | drop N | list")
	}
	switch pos[0] {
	case "create":
		_, err := sandbox.Create(ctx, c.repo(), c.out)
		return err
	case "drop":
		if len(pos) != 2 {
			return usage("usage: streamctl sandbox drop N")
		}
		n, err := strconv.Atoi(strings.TrimPrefix(pos[1], "sbx"))
		if err != nil {
			return usage("a sandbox is a number (sbx1 is 1)")
		}
		return sandbox.Drop(ctx, n, c.out)
	case "list":
		list, err := sandbox.List(ctx)
		if err != nil {
			return err
		}
		if len(list) == 0 {
			c.printf("no sandboxes\n")
		}
		for _, s := range list {
			c.printf("%s  %s\n", s.Name, s.Env())
		}
		return nil
	}
	return usage("unknown sandbox command %q", pos[0])
}

func runOps(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("ops"), args)
	if err != nil {
		return err
	}
	if len(pos) != 1 || pos[0] != "list" {
		return usage("usage: streamctl ops list")
	}
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	rows, err := pool.Query(ctx, `SELECT number, name, kind, phase, description, applied_at FROM ops_applied ORDER BY number`)
	if err != nil {
		return err
	}
	applied := map[string]bool{}
	c.printf("%-6s %-38s %-15s %-5s %-17s %s\n", "STEP", "NAME", "KIND", "PHASE", "APPLIED", "DESCRIPTION")
	for rows.Next() {
		var n int
		var name, kind, phase, desc string
		var at time.Time
		if err := rows.Scan(&n, &name, &kind, &phase, &desc, &at); err != nil {
			rows.Close()
			return err
		}
		applied[name] = true
		c.printf("%04d   %-38s %-15s %-5s %-17s %s\n", n, name, kind, phase, at.UTC().Format("2006-01-02 15:04"), desc)
	}
	rows.Close()
	steps, err := ledger.Load(c.repo())
	if err != nil {
		return err
	}
	for _, s := range steps {
		if !applied[s.Name] {
			c.printf("%04d   %-38s %-15s %-5s %-17s %s\n", s.Number, s.Name, s.Kind, s.PhaseName(), "pending", s.Description)
		}
	}
	return rows.Err()
}

func runProduce(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("produce")
	ns := fs.String("namespace", "", "produce into this namespace (a sandbox: sbx1)")
	version := fs.Int("schema-version", 0, "the version of the topic's subject to write with")
	partition := fs.Int("partition", -1, "partition (default: by key)")
	key := fs.String("key", "", "record key (default: the topic's key field of the value)")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 2 || *version <= 0 {
		return usage("usage: streamctl produce [--namespace NS] TOPIC --schema-version N JSON|@FILE")
	}
	if *ns != "" {
		os.Setenv("SY_NAMESPACE", *ns)
	}
	if topics.Namespace() == "" {
		return fmt.Errorf("produce: refusing to write to the deployed topics; give --namespace (a sandbox)")
	}
	cat, err := topics.Load(c.repo())
	if err != nil {
		return err
	}
	spec, ok := cat.Lookup(pos[0])
	if !ok || spec.ValueSubject == "" {
		return fmt.Errorf("produce: %s is not an Avro topic of topics.yaml", pos[0])
	}
	raw := pos[1]
	if _, err := os.Stat(raw); err == nil && !strings.HasPrefix(strings.TrimSpace(raw), "{") {
		raw = "@" + raw
	}
	if strings.HasPrefix(raw, "@") {
		data, err := os.ReadFile(raw[1:])
		if err != nil {
			return err
		}
		raw = string(data)
	}
	reg, err := registry.FromEnv()
	if err != nil {
		return err
	}
	sv, err := reg.Version(ctx, topics.Subject(spec.ValueSubject), *version)
	if registry.IsNotFound(err) {
		sv, err = reg.Version(ctx, spec.ValueSubject, *version)
	}
	if err != nil {
		return fmt.Errorf("produce: %s version %d: %w", spec.ValueSubject, *version, err)
	}
	schema, err := avro.ParseWithCache(sv.Schema, "", &avro.SchemaCache{})
	if err != nil {
		return err
	}
	var values []map[string]any
	dec := json.NewDecoder(strings.NewReader(raw))
	dec.UseNumber()
	for dec.More() {
		var v any
		if err := dec.Decode(&v); err != nil {
			return fmt.Errorf("produce: %w", err)
		}
		switch t := v.(type) {
		case map[string]any:
			values = append(values, t)
		case []any:
			for _, x := range t {
				m, ok := x.(map[string]any)
				if !ok {
					return fmt.Errorf("produce: a list must hold objects")
				}
				values = append(values, m)
			}
		default:
			return fmt.Errorf("produce: give a JSON object, a list of them, or one per line")
		}
	}
	// --partition writes where it says; without it a record goes to its key's partition, as the
	// producers of the topic would put it.
	partitioner := kgo.StickyKeyPartitioner(nil)
	if *partition >= 0 {
		partitioner = kgo.ManualPartitioner()
	}
	cl, err := kafkax.NewClient(append(kafkax.ProducerOptions(), kgo.RecordPartitioner(partitioner))...)
	if err != nil {
		return err
	}
	defer cl.Close()
	for _, v := range values {
		datum, err := toAvro(schema, v)
		if err != nil {
			return fmt.Errorf("produce: %w", err)
		}
		value, err := codec.EncodeGeneric(sv.ID, sv.Schema, datum)
		if err != nil {
			return fmt.Errorf("produce: %w", err)
		}
		k := *key
		if k == "" && spec.Key != "" {
			k = fmt.Sprint(v[spec.Key])
		}
		rec := &kgo.Record{Topic: topics.Topic(spec.Name), Key: []byte(k), Value: value}
		if *partition >= 0 {
			rec.Partition = int32(*partition)
		}
		res := cl.ProduceSync(ctx, rec)
		if err := res.FirstErr(); err != nil {
			return err
		}
		r, _ := res.First()
		c.printf("produced %s/%d@%d (schema %d)\n", r.Topic, r.Partition, r.Offset, sv.ID)
	}
	return nil
}

// toAvro converts a JSON value to the generic form the Avro encoder takes for a schema.
func toAvro(s avro.Schema, v any) (any, error) {
	switch t := s.(type) {
	case *avro.RefSchema:
		return toAvro(t.Schema(), v)
	case *avro.RecordSchema:
		m, ok := v.(map[string]any)
		if !ok {
			return nil, fmt.Errorf("%s: want an object", t.Name())
		}
		out := map[string]any{}
		for _, f := range t.Fields() {
			x, present := m[f.Name()]
			if !present {
				if !f.HasDefault() {
					return nil, fmt.Errorf("%s.%s is required", t.Name(), f.Name())
				}
				x = f.Default()
				if x == nil {
					out[f.Name()] = nil
					continue
				}
			}
			cv, err := toAvro(f.Type(), x)
			if err != nil {
				return nil, fmt.Errorf("%s.%w", t.Name(), err)
			}
			out[f.Name()] = cv
		}
		return out, nil
	case *avro.UnionSchema:
		if v == nil {
			return nil, nil
		}
		for _, branch := range t.Types() {
			if branch.Type() == avro.Null {
				continue
			}
			if cv, err := toAvro(branch, v); err == nil {
				name := string(branch.Type())
				if n, ok := branch.(avro.NamedSchema); ok {
					name = n.FullName()
				}
				if lt, ok := branch.(*avro.PrimitiveSchema); ok && lt.Logical() != nil {
					name = string(branch.Type()) + "." + string(lt.Logical().Type())
				}
				return map[string]any{name: cv}, nil
			}
		}
		return nil, fmt.Errorf("value %v fits no branch of the union", v)
	case *avro.EnumSchema:
		s, ok := v.(string)
		if !ok {
			return nil, fmt.Errorf("%s: want a symbol", t.Name())
		}
		return s, nil
	case *avro.ArraySchema:
		list, ok := v.([]any)
		if !ok {
			return nil, fmt.Errorf("want a list")
		}
		out := make([]any, 0, len(list))
		for _, x := range list {
			cv, err := toAvro(t.Items(), x)
			if err != nil {
				return nil, err
			}
			out = append(out, cv)
		}
		return out, nil
	case *avro.MapSchema:
		m, ok := v.(map[string]any)
		if !ok {
			return nil, fmt.Errorf("want an object")
		}
		out := map[string]any{}
		for k, x := range m {
			cv, err := toAvro(t.Values(), x)
			if err != nil {
				return nil, err
			}
			out[k] = cv
		}
		return out, nil
	case *avro.PrimitiveSchema:
		if lt := t.Logical(); lt != nil && (lt.Type() == avro.TimestampMillis || lt.Type() == avro.TimestampMicros) {
			switch x := v.(type) {
			case string:
				ts, err := time.Parse(time.RFC3339Nano, x)
				if err != nil {
					return nil, err
				}
				return ts.UTC(), nil
			case json.Number:
				n, err := x.Int64()
				if err != nil {
					return nil, err
				}
				return time.UnixMilli(n).UTC(), nil
			case time.Time:
				return x, nil
			}
			return nil, fmt.Errorf("want a time")
		}
		switch t.Type() {
		case avro.String:
			s, ok := v.(string)
			if !ok {
				return nil, fmt.Errorf("want a string, got %v", v)
			}
			return s, nil
		case avro.Bytes:
			s, ok := v.(string)
			if !ok {
				return nil, fmt.Errorf("want a string of bytes")
			}
			return []byte(s), nil
		case avro.Boolean:
			b, ok := v.(bool)
			if !ok {
				return nil, fmt.Errorf("want true or false")
			}
			return b, nil
		case avro.Int, avro.Long:
			n, err := number(v)
			if err != nil {
				return nil, err
			}
			if n != math.Trunc(n) {
				return nil, fmt.Errorf("want a whole number, got %v", v)
			}
			if t.Type() == avro.Int {
				return int(n), nil
			}
			return int64(n), nil
		case avro.Float:
			n, err := number(v)
			return float32(n), err
		case avro.Double:
			return number(v)
		}
	}
	return v, nil
}

func number(v any) (float64, error) {
	switch x := v.(type) {
	case json.Number:
		return x.Float64()
	case float64:
		return x, nil
	case int:
		return float64(x), nil
	case int64:
		return float64(x), nil
	}
	return 0, fmt.Errorf("want a number, got %v", v)
}

func runStores(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("stores"), args)
	if err != nil {
		return err
	}
	if len(pos) != 1 || pos[0] != "list" {
		return usage("usage: streamctl stores list")
	}
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	dir, err := stores.Load(ctx, pool)
	if err != nil {
		return err
	}
	c.printf("%-5s %-28s %-12s %-3s %-18s %s\n", "ID", "NAME", "CITY", "CC", "ZONE", "CURRENCY")
	for _, s := range dir.Stores() {
		c.printf("%-5s %-28s %-12s %-3s %-18s %s\n", s.ID, s.Name, s.City, s.Country, s.Timezone, s.Currency)
	}
	return nil
}

func runWarehouses(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("warehouses"), args)
	if err != nil {
		return err
	}
	if len(pos) != 1 || pos[0] != "list" {
		return usage("usage: streamctl warehouses list")
	}
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	dir, err := stores.Load(ctx, pool)
	if err != nil {
		return err
	}
	c.printf("%-6s %-26s %-12s %-3s %s\n", "ID", "NAME", "CITY", "CC", "STOCK CODE")
	for _, w := range dir.Warehouses() {
		c.printf("%-6s %-26s %-12s %-3s %s\n", w.ID, w.Name, w.City, w.Country, w.StockCode)
	}
	return nil
}

func runFinance(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("finance")
	day := fs.String("day", "", "the day (2006-01-02)")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 1 || pos[0] != "export" || *day == "" {
		return usage("usage: streamctl finance export --day D")
	}
	d, err := eventtime.ParseDay(*day)
	if err != nil {
		return usage("--day: %v", err)
	}
	pool, err := pg.Open(ctx, 3) // one connection holds the day's lock
	if err != nil {
		return err
	}
	defer pool.Close()
	dir, err := stores.Load(ctx, pool)
	if err != nil {
		return err
	}
	run, err := finance.ExportLocked(ctx, pool, dir, d, finance.Dir(c.repo()), finance.LockWait)
	if err != nil {
		return err
	}
	cur := make([]string, 0, len(run.DailyGross))
	for k := range run.DailyGross {
		cur = append(cur, k)
	}
	sort.Strings(cur)
	c.printf("finance export %s: run %d, %d orders, %d refunds, file %s\n", d, run.RunID, run.OrderCount, run.RefundCount, run.Path)
	for _, k := range cur {
		c.printf("  daily %s %d\n", k, run.DailyGross[k])
	}
	return nil
}

func runDev(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("dev"), args)
	if err != nil {
		return err
	}
	if len(pos) != 1 || pos[0] != "seed" {
		return usage("usage: streamctl dev seed")
	}
	db := kafkax.Lookup("PGDATABASE")
	if os.Getenv("PGDATABASE") != "" {
		db = os.Getenv("PGDATABASE")
	}
	if !strings.HasPrefix(db, "sy_sbx_") || topics.Namespace() == "" {
		return fmt.Errorf("dev seed: only into a sandbox (SY_NAMESPACE and PGDATABASE of streamctl sandbox create)")
	}
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	sql, err := os.ReadFile(filepath.Join(c.repo(), "db", "seed", "dev.sql"))
	if err != nil {
		return err
	}
	if _, err := pool.Exec(ctx, string(sql)); err != nil {
		return err
	}
	c.printf("dev seed: %s loaded into %s\n", "db/seed/dev.sql", db)
	return nil
}
