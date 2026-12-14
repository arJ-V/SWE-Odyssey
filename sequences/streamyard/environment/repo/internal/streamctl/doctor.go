package streamctl

// `streamctl doctor`: is this environment fit to work in? It checks the repository's own files
// agree with each other, that the identity reaches Kafka, the registry and Postgres, that the
// cluster has the topics the repository declares, that the database has the repository's
// migrations and ledger, and what the processes started by `up` are doing. Each finding is ok, a
// warning or a failure, with the command that fixes or explains it. Doctor reads; it changes
// nothing. It looks at the environment, not at the data in it: lag is `streamctl lag`, letters
// `dlq stats`, sinks `verify-sink`.

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/internal/deploy"
	"streamyard/internal/procs"
	"streamyard/internal/sandbox"
	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/ledger"
	"streamyard/pkg/metrics"
	"streamyard/pkg/registry"
	"streamyard/pkg/topics"
)

func init() {
	register("doctor", "check the environment: repository, credentials, cluster, registry, database, processes (--only AREA,...)", runDoctor)
}

// The areas doctor checks, in order.
var doctorAreas = []string{"repo", "identity", "cluster", "registry", "database", "processes"}

type severity int

const (
	sevOK severity = iota
	sevWarn
	sevFail
)

func (s severity) String() string { return [...]string{"ok  ", "WARN", "FAIL"}[s] }

// finding is one line of doctor's report.
type finding struct {
	sev    severity
	check  string
	detail string
	hint   string // what to run about it
}

type doctor struct {
	c        *cli
	root     string
	verbose  bool
	findings []finding
	pool     *pgxpool.Pool
	probes   map[string]procs.Probe
}

func (d *doctor) add(sev severity, check, detail, hint string) {
	d.findings = append(d.findings, finding{sev, check, detail, hint})
	line := fmt.Sprintf("%s %-18s %s", sev, check, detail)
	if hint != "" && sev != sevOK {
		line += " (" + hint + ")"
	}
	d.c.printf("%s\n", line)
}

func (d *doctor) ok(check, detail string)         { d.add(sevOK, check, detail, "") }
func (d *doctor) warn(check, detail, hint string) { d.add(sevWarn, check, detail, hint) }
func (d *doctor) fail(check, detail, hint string) { d.add(sevFail, check, detail, hint) }
func (d *doctor) reached(name string) bool        { p, ok := d.probes[name]; return ok && p.OK() }
func (d *doctor) okOrFail(err error, check, detail, hint string) {
	if err != nil {
		d.fail(check, err.Error(), hint)
		return
	}
	d.ok(check, detail)
}

func runDoctor(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("doctor")
	only := fs.String("only", "", "check only these areas (comma-separated: "+strings.Join(doctorAreas, ", ")+")")
	verbose := fs.Bool("verbose", false, "also show the last warning and error of each process's log")
	if _, err := parse(fs, args); err != nil {
		return err
	}
	areas := map[string]bool{}
	for _, a := range strings.Split(*only, ",") {
		if a = strings.TrimSpace(a); a == "" {
			continue
		}
		known := false
		for _, k := range doctorAreas {
			known = known || k == a
		}
		if !known {
			return usage("--only: unknown area %q (areas: %s)", a, strings.Join(doctorAreas, ", "))
		}
		areas[a] = true
	}
	want := func(a string) bool { return len(areas) == 0 || areas[a] }
	d := &doctor{c: c, root: c.repo(), verbose: *verbose, probes: map[string]procs.Probe{}}

	if want("cluster") || want("registry") || want("database") || want("identity") {
		for _, p := range procs.Probes(ctx, 10*time.Second) {
			d.probes[p.Name] = p
		}
		if d.reached("postgres") {
			d.pool = openPoolQuietly(ctx)
			if d.pool != nil {
				defer d.pool.Close()
			}
		}
	}
	checks := []struct {
		area string
		run  func(context.Context)
	}{
		{"repo", d.checkRepo},
		{"identity", d.checkIdentity},
		{"cluster", d.checkCluster},
		{"registry", d.checkRegistry},
		{"database", d.checkDatabase},
		{"processes", d.checkProcesses},
	}
	for _, ch := range checks {
		if want(ch.area) {
			ch.run(ctx)
		}
	}
	counts := map[severity]int{}
	for _, f := range d.findings {
		counts[f.sev]++
	}
	c.printf("doctor: %d ok, %d warning(s), %d failure(s)\n", counts[sevOK], counts[sevWarn], counts[sevFail])
	if counts[sevFail] > 0 {
		return errQuiet
	}
	return nil
}

func (d *doctor) checkRepo(ctx context.Context) {
	if data, err := os.ReadFile(d.root + "/go.mod"); err != nil || !strings.HasPrefix(string(data), "module streamyard\n") {
		d.fail("repository", d.root+" is not the streamyard repository", "run from the repository or give --repo")
		return
	}
	d.ok("repository", d.root)
	if cat, err := topics.Load(d.root); err != nil {
		d.fail("topics.yaml", err.Error(), topics.Path)
	} else {
		d.ok("topics.yaml", fmt.Sprintf("%d topic(s), %d retired", len(cat.Topics), len(cat.Retired)))
	}
	svcs, err := topics.LoadServices(d.root)
	if err != nil {
		d.fail("services.yaml", err.Error(), topics.ServicesPath)
	} else {
		d.ok("services.yaml", fmt.Sprintf("%d service(s), %d consumer group(s)", len(svcs.Services), len(svcs.Groups())))
	}
	reg, err := dlq.LoadRegistry(d.root)
	if err != nil {
		d.fail("dlq.yaml", err.Error(), dlq.RegistryPath)
	} else if svcs != nil {
		var missing []string
		for _, s := range svcs.Services {
			if s.DLQ && !reg.Has(s.Group) {
				missing = append(missing, s.Group)
			}
		}
		if len(missing) > 0 {
			d.fail("dlq.yaml", "groups that dead-letter but are not registered: "+strings.Join(missing, ", "), "ADR 0003")
		} else {
			d.ok("dlq.yaml", fmt.Sprintf("%d dead-letter topic(s) registered", len(reg.Topics)))
		}
	}
	steps, err := ledger.Load(d.root)
	if err == nil && len(steps) > 0 {
		d.ok("ledger", fmt.Sprintf("%d step(s), the last %04d %s", len(steps), steps[len(steps)-1].Number, steps[len(steps)-1].Name))
	} else {
		d.okOrFail(err, "ledger", "no steps in "+ledger.Dir+" (released steps are pruned, ADR 0005)", ledger.Dir)
	}
	if err == nil && len(steps) > 0 {
		d.checkLedgerLint(steps)
	}
	d.checkMigrationFiles()
	d.checkLockFile()
	d.checkContracts()
	d.checkAlerts()
	if p := gatePath(); fileExists(p) {
		d.ok("gate", p)
	} else {
		d.warn("gate", "sy-gate not found at "+p, "streamctl verify needs it; set SY_GATE")
	}
	if svcs != nil {
		d.checkBinaries(svcs)
	}
}

// checkLedgerLint is `streamctl ops lint` in one line (ADR 0024).
func (d *doctor) checkLedgerLint(steps []ledger.Step) {
	lc, err := lintContext(d.root)
	if err != nil {
		d.warn("ledger lint", err.Error(), "")
		return
	}
	findings := ledger.Lint(steps, lc)
	errs := ledger.Errors(findings)
	switch {
	case len(errs) > 0:
		d.fail("ledger lint", fmt.Sprintf("%d error(s), the first: %s", len(errs), errs[0]), "streamctl ops lint")
	case len(findings) > 0:
		d.warn("ledger lint", fmt.Sprintf("%d warning(s), the first: %s", len(findings), findings[0]), "streamctl ops lint")
	default:
		d.ok("ledger lint", "every step checks against the repository")
	}
}

// checkContracts is `streamctl schemas history` in one line (ADR 0025).
func (d *doctor) checkContracts() {
	subjects, findings, err := registry.CheckHistory(d.root)
	switch {
	case err != nil:
		d.fail("contracts", err.Error(), "schemas/")
	case len(findings) > 0:
		d.fail("contracts", fmt.Sprintf("%d problem(s), the first: %s", len(findings), findings[0]), "streamctl schemas history")
	case len(subjects) > 0:
		d.ok("contracts", fmt.Sprintf("%d subject(s), every version FULL with the one before", len(subjects)))
	}
}

// checkAlerts loads deploy/alerts.yaml as the platform's monitoring would (ADR 0022).
func (d *doctor) checkAlerts() {
	if !fileExists(d.root + "/" + metrics.AlertsPath) {
		return
	}
	alerts, err := metrics.LoadAlerts(d.root)
	if err != nil {
		d.fail("alerts", strings.ReplaceAll(err.Error(), "\n", "; "), "streamctl alerts")
		return
	}
	d.ok("alerts", fmt.Sprintf("%d alert(s), each with a runbook", len(alerts)))
}

func (d *doctor) checkMigrationFiles() {
	ms, err := deploy.LoadMigrations(d.root)
	if err != nil {
		d.fail("migrations", err.Error(), deploy.MigrationsDir)
		return
	}
	sum, err := deploy.ReadSum(d.root)
	if err != nil {
		d.fail("migrations", err.Error(), "streamctl db sum")
		return
	}
	var bad []string
	for _, m := range ms {
		if sum[m.Name] != m.Checksum {
			bad = append(bad, m.Name)
		}
	}
	if len(sum) != len(ms) || len(bad) > 0 {
		d.fail("migrations", fmt.Sprintf("%s does not match the files (%s)", deploy.SumPath, strings.Join(bad, ", ")), "streamctl db sum")
		return
	}
	d.ok("migrations", fmt.Sprintf("%d file(s), %s current", len(ms), deploy.SumPath))
}

func (d *doctor) checkLockFile() {
	have, err := registry.ReadLock(d.root)
	if err != nil {
		d.fail("registry.lock", err.Error(), "streamctl gen")
		return
	}
	want, err := registry.ComputeLock(d.root)
	if err != nil {
		d.fail("registry.lock", err.Error(), "schemas/")
		return
	}
	if fmt.Sprint(have) != fmt.Sprint(want) {
		d.fail("registry.lock", registry.LockPath+" does not match schemas/", "streamctl gen")
		return
	}
	d.ok("registry.lock", fmt.Sprintf("%d schema file(s), current", len(want)))
}

func (d *doctor) checkBinaries(svcs *topics.Services) {
	bins, newest, err := procs.Binaries(d.root, svcs)
	if err != nil {
		d.warn("build", err.Error(), "")
		return
	}
	var missing, stale []string
	for _, b := range bins {
		switch {
		case b.Built.IsZero():
			missing = append(missing, b.Service)
		case b.Stale:
			stale = append(stale, b.Service)
		}
	}
	switch {
	case len(missing) > 0:
		d.warn("build", "no binary in build/ for "+strings.Join(missing, ", "), "streamctl deploy --component build")
	case len(stale) > 0:
		d.warn("build", fmt.Sprintf("older than %s: %s", newest, strings.Join(stale, ", ")), "streamctl deploy --component build")
	default:
		d.ok("build", fmt.Sprintf("%d service binaries, newer than every source", len(bins)))
	}
}

func (d *doctor) checkIdentity(ctx context.Context) {
	id, err := kafkax.FromEnv()
	if err != nil {
		d.fail("credentials", err.Error(), "SY_CREDENTIALS names the issued credentials file")
		return
	}
	src := "the environment"
	if f := os.Getenv("SY_CREDENTIALS"); f != "" {
		src = f
	}
	d.ok("credentials", fmt.Sprintf("user %s, %d broker address(es), from %s", orDash(id.User), len(id.Brokers), src))
	if ns := topics.Namespace(); ns != "" {
		d.ok("namespace", ns+" (a sandbox: topics, groups and subjects are prefixed)")
	} else {
		d.ok("namespace", "none (the deployed environment)")
	}
	if d.reached("kafka") {
		d.checkAccess(ctx, id.User)
	}
}

// checkAccess compares what each service needs on the cluster with what this identity is granted
// (ADR 0023): a process started with these credentials, by `up` or in a sandbox, runs as this
// user. A cluster that does not let the identity read its ACLs is a warning, not a failure.
func (d *doctor) checkAccess(ctx context.Context, user string) {
	svcs, err := topics.LoadServices(d.root)
	if err != nil {
		return
	}
	var groups []string
	if reg, err := dlq.LoadRegistry(d.root); err == nil {
		for _, e := range reg.Topics {
			groups = append(groups, e.Group)
		}
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return
	}
	defer cl.Close()
	var lacking []string
	checked := 0
	for _, svc := range svcs.Services {
		missing, err := kafkax.CheckService(ctx, adm, user, svc, groups)
		if err != nil {
			d.warn("access", "the cluster's ACLs cannot be read with this identity: "+err.Error(), "docs/runbooks/access-denied.md")
			return
		}
		checked++
		for _, m := range missing {
			lacking = append(lacking, svc.Name+": "+m)
		}
	}
	if len(lacking) > 0 {
		d.warn("access", fmt.Sprintf("%s lacks %d grant(s) its services need, the first: %s", user, len(lacking), lacking[0]),
			"docs/runbooks/access-denied.md")
		return
	}
	d.ok("access", fmt.Sprintf("%s holds what the %d service(s) need", user, checked))
}

func (d *doctor) probe(name, check, hint string) bool {
	p, ok := d.probes[name]
	if !ok {
		return false
	}
	if !p.OK() {
		d.fail(check, p.Err.Error(), hint)
		return false
	}
	d.ok(check, fmt.Sprintf("%s (%s)", p.Detail, p.Took.Round(time.Millisecond)))
	return true
}

func (d *doctor) checkCluster(ctx context.Context) {
	if !d.probe("kafka", "kafka", "check KAFKA_BROKERS and the credentials") {
		return
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		d.fail("topics", err.Error(), "")
		return
	}
	defer cl.Close()
	meta, err := adm.Metadata(ctx)
	if err != nil {
		d.fail("topics", err.Error(), "")
		return
	}
	cat, err := topics.Load(d.root)
	if err != nil {
		return
	}
	var missing, wrong, retiredLive []string
	declared := map[string]bool{}
	for _, t := range cat.Topics {
		full := topics.Topic(t.Name)
		declared[full] = true
		td, ok := meta.Topics[full]
		switch {
		case !ok || td.Err != nil:
			missing = append(missing, t.Name)
		case int32(len(td.Partitions)) != t.Partitions:
			wrong = append(wrong, fmt.Sprintf("%s has %d partitions, %d declared", t.Name, len(td.Partitions), t.Partitions))
		}
	}
	for _, r := range cat.Retired {
		if td, ok := meta.Topics[topics.Topic(r.Name)]; ok && td.Err == nil {
			retiredLive = append(retiredLive, r.Name)
		}
	}
	if reg, err := dlq.LoadRegistry(d.root); err == nil {
		for _, n := range reg.TopicNames() {
			full := topics.Topic(n)
			declared[full] = true
			if td, ok := meta.Topics[full]; !ok || td.Err != nil {
				missing = append(missing, n)
			}
		}
	}
	switch {
	case len(missing) > 0:
		d.warn("topics", "declared but not on the cluster: "+strings.Join(missing, ", "), "streamctl deploy --component topics")
	case len(wrong) > 0:
		d.fail("topics", strings.Join(wrong, "; "), "deploy never changes a partition count")
	default:
		d.ok("topics", fmt.Sprintf("every declared topic exists (%d)", len(declared)))
	}
	if len(retiredLive) > 0 {
		d.warn("retired topics", "still on the cluster: "+strings.Join(retiredLive, ", "), "a topic.delete step removes them (streamctl ops list)")
	}
	var others []string
	ns := topics.Namespace()
	for full := range meta.Topics {
		if declared[full] || strings.HasPrefix(full, "_") || strings.HasPrefix(full, "__") {
			continue
		}
		if (ns == "" && sandbox.IsNamespaced(full)) || (ns != "" && !strings.HasPrefix(full, ns+".")) {
			continue
		}
		others = append(others, topics.Strip(full))
	}
	sort.Strings(others)
	if len(others) > 0 {
		d.ok("other topics", fmt.Sprintf("%d on the cluster not declared here: %s", len(others), strings.Join(others, ", ")))
	}
	if list, err := sandbox.List(ctx); err == nil {
		names := make([]string, 0, len(list))
		for _, s := range list {
			names = append(names, s.Name)
		}
		switch {
		case len(list) >= sandbox.MaxLive:
			d.warn("sandboxes", fmt.Sprintf("%d live (%s): the limit; create refuses another", len(list), strings.Join(names, ", ")), "streamctl sandbox drop N")
		case len(list) > 0:
			d.ok("sandboxes", fmt.Sprintf("%d live: %s", len(list), strings.Join(names, ", ")))
		default:
			d.ok("sandboxes", "none")
		}
	}
}

func (d *doctor) checkRegistry(ctx context.Context) {
	if !d.probe("registry", "registry", "check SR_URL and the credentials") {
		return
	}
	reg, err := registry.FromEnv()
	if err != nil {
		return
	}
	local, err := registry.LocalSubjects(d.root)
	if err != nil {
		d.fail("schemas", err.Error(), "schemas/")
		return
	}
	names := make([]string, 0, len(local))
	for s := range local {
		names = append(names, s)
	}
	sort.Strings(names)
	var unregistered, differ []string
	n := 0
	for _, name := range names {
		subject := topics.Subject(name)
		live, err := reg.Versions(ctx, subject)
		if err != nil && !registry.IsNotFound(err) {
			d.fail("schemas", fmt.Sprintf("%s: %v", subject, err), "")
			return
		}
		have := map[int]bool{}
		for _, v := range live {
			have[v] = true
		}
		for _, v := range local[name] {
			n++
			if !have[v.Version] {
				unregistered = append(unregistered, fmt.Sprintf("%s v%d", subject, v.Version))
				continue
			}
			sv, err := reg.Version(ctx, subject, v.Version)
			if err != nil {
				d.fail("schemas", fmt.Sprintf("%s v%d: %v", subject, v.Version, err), "")
				return
			}
			want, werr := registry.Fingerprint(v.Text)
			got, gerr := registry.Fingerprint(sv.Schema)
			if werr != nil || gerr != nil || want != got {
				differ = append(differ, fmt.Sprintf("%s v%d", subject, v.Version))
			}
		}
	}
	switch {
	case len(differ) > 0:
		d.fail("schemas", "registered differently from schemas/: "+strings.Join(differ, ", "), "streamctl check-schemas")
	case len(unregistered) > 0:
		d.warn("schemas", "not registered yet: "+strings.Join(unregistered, ", "), "streamctl deploy --component schemas registers them")
	default:
		d.ok("schemas", fmt.Sprintf("every version in schemas/ is registered as written (%d)", n))
	}
}

func (d *doctor) checkDatabase(ctx context.Context) {
	if !d.probe("postgres", "postgres", "check PGHOST, PGDATABASE and the credentials") || d.pool == nil {
		return
	}
	ms, err := deploy.LoadMigrations(d.root)
	if err == nil {
		applied := map[string]string{}
		rows, qerr := d.pool.Query(ctx, `SELECT version, checksum FROM schema_migrations`)
		if qerr == nil {
			for rows.Next() {
				var v, sum string
				if rows.Scan(&v, &sum) == nil {
					applied[v] = sum
				}
			}
			rows.Close()
		}
		var pending, changed []string
		for _, m := range ms {
			sum, ok := applied[m.Name]
			switch {
			case !ok:
				pending = append(pending, m.Name)
			case sum != m.Checksum:
				changed = append(changed, m.Name)
			}
			delete(applied, m.Name)
		}
		unknown := make([]string, 0, len(applied))
		for v := range applied {
			unknown = append(unknown, v)
		}
		sort.Strings(unknown)
		switch {
		case qerr != nil:
			d.fail("schema", qerr.Error(), "")
		case len(changed) > 0:
			d.fail("schema", "applied migrations whose files changed: "+strings.Join(changed, ", "), "applied migrations are never edited (ADR 0005)")
		case len(unknown) > 0:
			d.warn("schema", "applied migrations this tree does not have: "+strings.Join(unknown, ", "), "a newer release was deployed here")
		case len(pending) > 0:
			d.warn("schema", fmt.Sprintf("%d migration(s) not applied: %s", len(pending), strings.Join(pending, ", ")), "streamctl deploy --component migrate")
		default:
			d.ok("schema", fmt.Sprintf("all %d migrations applied", len(ms)))
		}
	}
	steps, err := ledger.Load(d.root)
	if err == nil {
		var applied []ledger.Applied
		rows, qerr := d.pool.Query(ctx, `SELECT number, name, kind, phase, description, checksum, applied_at, applied_by FROM ops_applied ORDER BY number`)
		if qerr == nil {
			for rows.Next() {
				var a ledger.Applied
				if rows.Scan(&a.Number, &a.Name, &a.Kind, &a.Phase, &a.Description, &a.Checksum, &a.AppliedAt, &a.AppliedBy) == nil {
					applied = append(applied, a)
				}
			}
			rows.Close()
		}
		pending, perr := ledger.Pending(steps, applied)
		switch {
		case qerr != nil:
			d.fail("ledger state", qerr.Error(), "")
		case perr != nil:
			d.fail("ledger state", perr.Error(), "streamctl ops list")
		case len(pending) > 0:
			names := make([]string, 0, len(pending))
			for _, s := range pending {
				names = append(names, fmt.Sprintf("%04d", s.Number))
			}
			d.warn("ledger state", fmt.Sprintf("%d step(s) pending: %s", len(pending), strings.Join(names, ", ")), "streamctl deploy --component ops")
		default:
			d.ok("ledger state", fmt.Sprintf("%d step(s) applied, none pending", len(applied)))
		}
	}
	if stopped, err := paused(ctx); err == nil {
		if len(stopped) == 0 {
			d.ok("paused services", "none")
		} else {
			var parts []string
			for s, by := range stopped {
				parts = append(parts, s+" (by "+by+")")
			}
			sort.Strings(parts)
			d.warn("paused services", strings.Join(parts, ", "), "up skips them until a service.resume step")
		}
	}
}

func (d *doctor) checkProcesses(ctx context.Context) {
	svcs, err := topics.LoadServices(d.root)
	if err != nil {
		return
	}
	running := 0
	insts := procs.Instances(d.root, svcs)
	for _, inst := range insts {
		switch inst.State() {
		case "running":
			running++
			detail := fmt.Sprintf("running (pid %d) since %s", inst.PID, inst.Since.UTC().Format(time.RFC3339))
			sev := sevOK
			if inst.LogSize >= 0 {
				if s, err := procs.ScanLog(inst.Log, 256<<10); err == nil {
					detail += fmt.Sprintf("; log tail: %d line(s), %d WARN, %d ERROR", s.Lines, s.Count("WARN"), s.Count("ERROR"))
					if s.Count("ERROR") > 0 {
						sev = sevWarn
					}
					if d.verbose {
						for _, l := range []*procs.LogLine{s.LastWarn, s.LastError} {
							if l != nil {
								detail += fmt.Sprintf("; last %s %s %q", l.Level, l.Time.UTC().Format(time.RFC3339), l.Msg)
							}
						}
					}
				}
			}
			d.add(sev, inst.Name(), detail, "var/log/"+inst.Name()+".log")
		case "exited":
			d.warn(inst.Name(), fmt.Sprintf("exited (pid %d is gone)", inst.PID), "see var/log/"+inst.Name()+".log; streamctl up starts it")
		}
	}
	if running == 0 {
		d.ok("processes", "none running (streamctl up starts them)")
	}
	for _, s := range procs.Strays(d.root, svcs) {
		if s.Alive {
			d.warn(s.Name(), fmt.Sprintf("running (pid %d) but not in %s", s.PID, topics.ServicesPath), "streamctl down stops it")
		}
	}
}

func fileExists(p string) bool {
	if _, err := os.Stat(p); err == nil {
		return true
	}
	_, err := exec.LookPath(p)
	return err == nil
}
