package ledger

// Lint checks a ledger against the repository it ships with, before any deploy runs it. Load
// checks each step by itself and Pending checks the tree against ops_applied; Lint checks what only
// the rest of the repository can say: that a step names topics, groups, services and subjects the
// release has, and keeps to the ADRs (0001 owned subjects stay FULL, 0005 schema changes are
// migrations and a step runs in deploy's transaction, 0008 another team's topics and subjects are
// not ours to change, 0015 partition counts never change, C7 a deleted topic is retired first).
// Errors are what a reviewer must not merge; warnings are worth a second look.

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

// Context is what a ledger is checked against.
type Context struct {
	Catalog  *topics.Catalog
	Services *topics.Services
	DLQ      *dlq.Registry
	Subjects map[string]bool   // owned subjects (directories of schemas/)
	Ops      func(string) bool // registered operations; nil: not checked
	Now      time.Time
}

// LoadContext reads the catalog, services, dead-letter registry and owned subjects of the
// repository at root.
func LoadContext(root string) (*Context, error) {
	cat, err := topics.Load(root)
	if err != nil {
		return nil, err
	}
	svcs, err := topics.LoadServices(root)
	if err != nil {
		return nil, err
	}
	reg, err := dlq.LoadRegistry(root)
	if err != nil {
		return nil, err
	}
	c := &Context{Catalog: cat, Services: svcs, DLQ: reg, Subjects: map[string]bool{}, Now: time.Now()}
	entries, err := os.ReadDir(filepath.Join(root, "schemas"))
	if err != nil && !os.IsNotExist(err) {
		return nil, err
	}
	for _, e := range entries {
		if e.IsDir() && e.Name() != "consumers" {
			c.Subjects[e.Name()] = true
		}
	}
	return c, nil
}

// Severities of a finding.
const (
	SevError   = "error"
	SevWarning = "warning"
)

// Finding is one thing Lint says about a step (Step is "" for the ledger as a whole).
type Finding struct {
	Step     string
	Severity string
	Msg      string
}

func (f Finding) String() string {
	where := f.Step
	if where == "" {
		where = Dir
	}
	return fmt.Sprintf("%s: %s: %s", where, f.Severity, f.Msg)
}

// Errors returns the findings that are errors.
func Errors(fs []Finding) []Finding {
	var out []Finding
	for _, f := range fs {
		if f.Severity == SevError {
			out = append(out, f)
		}
	}
	return out
}

// Compatibility levels the registry accepts.
var Compatibility = map[string]bool{
	"BACKWARD": true, "BACKWARD_TRANSITIVE": true, "FORWARD": true, "FORWARD_TRANSITIVE": true,
	"FULL": true, "FULL_TRANSITIVE": true, "NONE": true,
}

// topicConfigs are the topic configs a step may set, and the shape of their values.
var topicConfigs = map[string]string{
	"cleanup.policy": "policy", "compression.type": "compression", "message.timestamp.type": "timestamp",
	"retention.ms": "int", "retention.bytes": "int", "segment.ms": "int", "segment.bytes": "int",
	"delete.retention.ms": "int", "min.compaction.lag.ms": "int", "max.compaction.lag.ms": "int",
	"max.message.bytes": "int", "min.insync.replicas": "int", "min.cleanable.dirty.ratio": "ratio",
	"unclean.leader.election.enable": "bool",
}

var opName = regexp.MustCompile(`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`)

var placeholder = regexp.MustCompile(`(?i)^\s*(todo|tbd|fixme|xxx|wip|\.+|-+)\s*$|\b(TODO|FIXME)\b`)

// Lint checks steps (in number order, as Load returns them) against the repository.
func Lint(steps []Step, c *Context) []Finding {
	var out []Finding
	add := func(s Step, sev, format string, a ...any) {
		out = append(out, Finding{Step: s.Name, Severity: sev, Msg: fmt.Sprintf(format, a...)})
	}
	for i, s := range steps {
		if placeholder.MatchString(s.Description) {
			add(s, SevWarning, "the description %q says nothing a reader of ops list can use", strings.TrimSpace(s.Description))
		}
		if i > 0 && s.Number > steps[i-1].Number+1 {
			skipped := fmt.Sprintf("number %04d is", s.Number-1)
			if s.Number-1 > steps[i-1].Number+1 {
				skipped = fmt.Sprintf("numbers %04d to %04d are", steps[i-1].Number+1, s.Number-1)
			}
			add(s, SevWarning, "%s skipped; steps take the next free number", skipped)
		}
		switch s.Kind {
		case "topic.config":
			c.lintTopicConfig(s, add)
		case "topic.delete":
			c.lintTopicDelete(s, add)
		case "group.seek":
			c.lintSeek(s, add)
		case "group.delete":
			if svc, ok := c.serviceOfGroup(s.Group); ok {
				add(s, SevError, "group %s is %s's consumer group, which this release still runs (remove the service first)", s.Group, svc.Name)
			}
		case "registry.config":
			c.lintRegistry(s, add)
		case "sql":
			lintSQL(s, add)
		case "go":
			if !opName.MatchString(s.Op) {
				add(s, SevError, "operation %q is not a kebab-case name (internal/ops registers names like rebuild-preview)", s.Op)
			} else if c.Ops != nil && !c.Ops(s.Op) {
				add(s, SevError, "operation %s is not registered in internal/ops", s.Op)
			}
		case "service.pause", "service.resume":
			if _, ok := c.Services.Lookup(s.Service); !ok {
				add(s, SevError, "deploy/services.yaml has no service %s", s.Service)
			}
			if s.Kind == "service.pause" && !resumedLater(steps[i+1:], s.Service) {
				add(s, SevWarning, "%s stays paused after this release (no later service.resume in the tree)", s.Service)
			}
		}
	}
	return out
}

type addFunc func(s Step, sev, format string, a ...any)

func resumedLater(rest []Step, service string) bool {
	for _, s := range rest {
		if s.Kind == "service.resume" && s.Service == service {
			return true
		}
	}
	return false
}

func (c *Context) serviceOfGroup(group string) (topics.ServiceSpec, bool) {
	for _, svc := range c.Services.Services {
		if svc.Group == group {
			return svc, true
		}
	}
	return topics.ServiceSpec{}, false
}

// dlqEntry returns the registry entry of a dead-letter topic name.
func (c *Context) dlqEntry(topic string) (dlq.Entry, bool) {
	if !strings.HasPrefix(topic, topics.DLQPrefix) || c.DLQ == nil {
		return dlq.Entry{}, false
	}
	group := strings.TrimPrefix(topic, topics.DLQPrefix)
	for _, e := range c.DLQ.Topics {
		if e.Group == group {
			return e, true
		}
	}
	return dlq.Entry{}, false
}

func (c *Context) lintTopicConfig(s Step, add addFunc) {
	spec, declared := c.Catalog.Lookup(s.Topic)
	_, isDLQ := c.dlqEntry(s.Topic)
	switch {
	case declared && !spec.IsManaged():
		add(s, SevError, "%s is owned by %s (managed: false, ADR 0008): deploy never changes its configs", s.Topic, spec.Owner)
		return
	case !declared && !isDLQ:
		add(s, SevError, "%s is neither declared in %s nor a registered dead-letter topic", s.Topic, topics.Path)
		return
	}
	keys := make([]string, 0, len(s.Configs))
	for k := range s.Configs {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	var declaredCfg map[string]string
	if declared {
		declaredCfg = c.Catalog.EffectiveConfigs(spec)
	}
	for _, k := range keys {
		v := s.Configs[k]
		shape, ok := topicConfigs[k]
		if k == "partitions" || k == "num.partitions" {
			add(s, SevError, "a topic's partition count never changes (ADR 0015); a new count is a new topic")
			continue
		}
		if !ok {
			add(s, SevError, "%s is not a topic config this ledger sets", k)
			continue
		}
		if msg := checkShape(shape, v); msg != "" {
			add(s, SevError, "%s=%q: %s", k, v, msg)
			continue
		}
		if want, ok := declaredCfg[k]; ok && want != v {
			add(s, SevWarning, "%s declares %s=%s for %s; the topics component of the next deploy sets it back unless %s changes too", topics.Path, k, want, s.Topic, topics.Path)
		}
	}
}

func checkShape(shape, v string) string {
	switch shape {
	case "int":
		if _, err := strconv.ParseInt(v, 10, 64); err != nil {
			return "want an integer"
		}
	case "ratio":
		f, err := strconv.ParseFloat(v, 64)
		if err != nil || f < 0 || f > 1 {
			return "want a number from 0 to 1"
		}
	case "bool":
		if v != "true" && v != "false" {
			return "want true or false"
		}
	case "policy":
		parts := strings.Split(v, ",")
		for _, p := range parts {
			if p = strings.TrimSpace(p); p != "delete" && p != "compact" {
				return "want delete, compact or compact,delete"
			}
		}
	case "compression":
		switch v {
		case "producer", "uncompressed", "gzip", "snappy", "lz4", "zstd":
		default:
			return "want producer, uncompressed, gzip, snappy, lz4 or zstd"
		}
	case "timestamp":
		if v != "CreateTime" && v != "LogAppendTime" {
			return "want CreateTime or LogAppendTime"
		}
	}
	return ""
}

func (c *Context) lintTopicDelete(s Step, add addFunc) {
	if e, ok := c.dlqEntry(s.Topic); ok {
		if !e.Retired {
			add(s, SevError, "%s is the dead-letter topic of a live %s entry; mark it retired first", s.Topic, dlq.RegistryPath)
		}
		return
	}
	if _, declared := c.Catalog.Lookup(s.Topic); declared {
		add(s, SevError, "%s is still declared in %s; move it to retired: in the same release (C7)", s.Topic, topics.Path)
		return
	}
	if !c.Catalog.IsRetired(s.Topic) {
		add(s, SevError, "%s is not on the retired list of %s", s.Topic, topics.Path)
	}
}

func (c *Context) lintSeek(s Step, add addFunc) {
	svc, hasSvc := c.serviceOfGroup(s.Group)
	if !hasSvc {
		add(s, SevWarning, "no service of deploy/services.yaml consumes with group %s", s.Group)
	}
	inTopics := map[string]bool{}
	for _, t := range s.Topics {
		inTopics[t] = true
		spec, ok := c.Catalog.Lookup(t)
		if !ok {
			add(s, SevError, "%s is not declared in %s", t, topics.Path)
			continue
		}
		if hasSvc && len(svc.Topics) > 0 && !contains(svc.Topics, t) {
			add(s, SevWarning, "%s (group %s) does not consume %s", svc.Name, s.Group, t)
		}
		for p, off := range s.ToOffsets[t] {
			if p < 0 || p >= spec.Partitions {
				add(s, SevError, "%s has partitions 0-%d, not %d", t, spec.Partitions-1, p)
			}
			if off < 0 {
				add(s, SevError, "offset %d of %s/%d is negative", off, t, p)
			}
		}
	}
	for t := range s.ToOffsets {
		if !inTopics[t] {
			add(s, SevError, "to_offsets names %s, which is not in topics", t)
		}
	}
	if s.ToTime != "" && !c.Now.IsZero() {
		if when, err := s.SeekTime(); err == nil && when.After(c.Now) {
			add(s, SevWarning, "to_time %s is in the future: the group would skip everything up to then", s.ToTime)
		}
	}
}

func (c *Context) lintRegistry(s Step, add addFunc) {
	level := strings.ToUpper(s.Compat)
	if !Compatibility[level] || level != s.Compat {
		add(s, SevError, "compatibility %q is not one of the registry's levels (upper case)", s.Compat)
		return
	}
	for _, t := range c.Catalog.Topics {
		if t.ValueSubject == s.Subject && !t.IsManaged() {
			add(s, SevError, "%s is the subject of %s, owned by %s (ADR 0008)", s.Subject, t.Name, t.Owner)
			return
		}
	}
	if c.Subjects[s.Subject] {
		if level != "FULL" && level != "FULL_TRANSITIVE" {
			add(s, SevError, "%s is an owned subject: it stays FULL (ADR 0001) and is never lowered", s.Subject)
		}
		return
	}
	add(s, SevWarning, "%s is not an owned subject (schemas/%s/) or a declared topic's subject", s.Subject, s.Subject)
}

func contains(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

var (
	sqlDDL      = regexp.MustCompile(`(?i)^\s*(CREATE|ALTER|DROP|COMMENT\s+ON|GRANT|REVOKE|REINDEX|CLUSTER|VACUUM)\b`)
	sqlTxn      = regexp.MustCompile(`(?i)^\s*(BEGIN|COMMIT|ROLLBACK|START\s+TRANSACTION|END|SAVEPOINT|RELEASE)\b`)
	sqlSet      = regexp.MustCompile(`(?i)^\s*SET\s+(SESSION\s+)?(search_path|role|session_authorization)\b`)
	sqlWholeTab = regexp.MustCompile(`(?i)^\s*(UPDATE|DELETE\s+FROM)\s`)
	sqlWhere    = regexp.MustCompile(`(?i)\bWHERE\b`)
)

func lintSQL(s Step, add addFunc) {
	for _, stmt := range Statements(s.SQL) {
		first := strings.Fields(stmt)
		head := strings.ToUpper(strings.Join(first[:min(2, len(first))], " "))
		switch {
		case sqlDDL.MatchString(stmt):
			add(s, SevError, "%s... changes the schema: that is a migration (db/migrations, ADR 0005)", head)
		case sqlTxn.MatchString(stmt):
			add(s, SevError, "%s: a sql step runs in deploy's own transaction, with its ops_applied row", head)
		case sqlSet.MatchString(stmt):
			add(s, SevError, "%s...: a step runs as the deploy identity in schema sy; it does not change either", head)
		case sqlWholeTab.MatchString(stmt) && !sqlWhere.MatchString(stmt):
			add(s, SevWarning, "%s without WHERE changes every row of the table", head)
		}
	}
}

// Statements splits SQL into statements, with comments removed and string literals, quoted
// identifiers and dollar-quoted bodies kept whole (a ';' inside them does not split).
func Statements(sql string) []string {
	var (
		out []string
		cur strings.Builder
	)
	flush := func() {
		if st := strings.TrimSpace(cur.String()); st != "" {
			out = append(out, st)
		}
		cur.Reset()
	}
	for i := 0; i < len(sql); i++ {
		ch := sql[i]
		switch {
		case ch == '-' && i+1 < len(sql) && sql[i+1] == '-':
			for i < len(sql) && sql[i] != '\n' {
				i++
			}
			cur.WriteByte(' ')
		case ch == '/' && i+1 < len(sql) && sql[i+1] == '*':
			end := strings.Index(sql[i+2:], "*/")
			if end < 0 {
				i = len(sql)
			} else {
				i += end + 3
			}
			cur.WriteByte(' ')
		case ch == '\'' || ch == '"':
			j := i + 1
			for j < len(sql) {
				if sql[j] == ch {
					if j+1 < len(sql) && sql[j+1] == ch { // a quote written twice is one quote
						j += 2
						continue
					}
					break
				}
				j++
			}
			cur.WriteString(sql[i:min(j+1, len(sql))])
			i = j
		case ch == '$':
			if tag := dollarTag(sql[i:]); tag != "" {
				end := strings.Index(sql[i+len(tag):], tag)
				if end < 0 {
					cur.WriteString(sql[i:])
					i = len(sql)
				} else {
					stop := i + len(tag) + end + len(tag)
					cur.WriteString(sql[i:stop])
					i = stop - 1
				}
				continue
			}
			cur.WriteByte(ch)
		case ch == ';':
			flush()
		default:
			cur.WriteByte(ch)
		}
	}
	flush()
	return out
}

var dollarQuote = regexp.MustCompile(`^\$([A-Za-z_][A-Za-z0-9_]*)?\$`)

func dollarTag(s string) string { return dollarQuote.FindString(s) }
