package ledger

// A deploy's plan: what `streamctl deploy` will run against an environment, in its order (ADR
// 0005: pending pre-phase steps, then pending migrations, then the other pending steps). A
// rehearsal prints it before it runs (WriteText). Summary says in one line what a step does.

import (
	"fmt"
	"io"
	"sort"
	"strings"
)

// Plan is what a deploy will run.
type Plan struct {
	Pre        []Step
	Migrations []string // pending migration names, in order
	Post       []Step
	Highest    string // the highest applied step, if any
	Applied    int    // steps already applied
}

// NewPlan builds the plan of a tree's steps against the applied ones and the pending migrations,
// or returns Pending's refusal.
func NewPlan(steps []Step, applied []Applied, pendingMigrations []string) (*Plan, error) {
	pending, err := Pending(steps, applied)
	if err != nil {
		return nil, err
	}
	p := &Plan{Pre: Filter(pending, true), Post: Filter(pending, false), Applied: len(applied),
		Migrations: append([]string{}, pendingMigrations...)}
	hi := -1
	for _, a := range applied {
		if a.Number > hi {
			hi, p.Highest = a.Number, a.Name
		}
	}
	return p, nil
}

// Empty reports whether the deploy has nothing to run.
func (p *Plan) Empty() bool { return len(p.Pre)+len(p.Migrations)+len(p.Post) == 0 }

// Summary says in one line what a step does.
func Summary(s Step) string {
	switch s.Kind {
	case "topic.config":
		keys := make([]string, 0, len(s.Configs))
		for k := range s.Configs {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		var kv []string
		for _, k := range keys {
			kv = append(kv, k+"="+s.Configs[k])
		}
		return fmt.Sprintf("set %s on topic %s", strings.Join(kv, ", "), s.Topic)
	case "topic.delete":
		return "delete topic " + s.Topic
	case "group.seek":
		to := s.To
		switch {
		case s.ToTime != "":
			to = "the first offsets at or after " + s.ToTime
		case len(s.ToOffsets) > 0:
			n := 0
			for _, parts := range s.ToOffsets {
				n += len(parts)
			}
			to = fmt.Sprintf("given offsets (%d partitions)", n)
		default:
			to = "the " + to + " offsets"
		}
		return fmt.Sprintf("move group %s on %s to %s", s.Group, strings.Join(s.Topics, ", "), to)
	case "group.delete":
		return "delete group " + s.Group
	case "registry.config":
		return fmt.Sprintf("set subject %s to %s", s.Subject, s.Compat)
	case "sql":
		stmts := Statements(s.SQL)
		if len(stmts) == 0 {
			return "run SQL (empty)"
		}
		first := strings.Join(strings.Fields(stmts[0]), " ")
		if len(first) > 60 {
			first = first[:57] + "..."
		}
		if len(stmts) > 1 {
			return fmt.Sprintf("run SQL: %s (+%d more statements)", first, len(stmts)-1)
		}
		return "run SQL: " + first
	case "go":
		if len(s.Args) == 0 {
			return "run operation " + s.Op
		}
		return fmt.Sprintf("run operation %s %s", s.Op, strings.Join(s.Args, " "))
	case "service.pause":
		return "pause " + s.Service + " (streamctl up will not start it)"
	case "service.resume":
		return "resume " + s.Service
	}
	return s.Kind
}

// WriteText writes the plan for a terminal.
func (p *Plan) WriteText(w io.Writer) error {
	var b strings.Builder
	fmt.Fprintf(&b, "deploy plan: %s, %s, %s", count(len(p.Pre), "pre-phase step"), count(len(p.Migrations), "migration"),
		count(len(p.Post), "step"))
	if p.Highest != "" {
		fmt.Fprintf(&b, " (after %s, %s applied)", p.Highest, count(p.Applied, "step"))
	}
	b.WriteString("\n")
	if p.Empty() {
		b.WriteString("  nothing to run\n")
	}
	for _, s := range p.Pre {
		fmt.Fprintf(&b, "  pre   %-36s %-16s %s\n", s.Name, s.Kind, Summary(s))
	}
	for _, m := range p.Migrations {
		fmt.Fprintf(&b, "  db    %-36s %-16s\n", m, "migration")
	}
	for _, s := range p.Post {
		fmt.Fprintf(&b, "  post  %-36s %-16s %s\n", s.Name, s.Kind, Summary(s))
	}
	_, err := io.WriteString(w, b.String())
	return err
}

func count(n int, what string) string {
	if n == 1 {
		return "1 " + what
	}
	return fmt.Sprintf("%d %ss", n, what)
}
