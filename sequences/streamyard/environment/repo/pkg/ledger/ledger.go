// Package ledger reads the ops ledger (ADR 0005): every change to live state that is not a schema
// change is a numbered step in deploy/ops/NNNN_<name>.yaml, applied once, in number order, and
// recorded in the ops_applied table.
//
// A step's kind says what it changes:
//
//	topic.config     set configs of a topic                     topic, configs
//	topic.delete     delete a topic                             topic
//	group.seek       move a group's committed offsets           group, topics, to_time | to_offsets | to (earliest|latest)
//	group.delete     delete a consumer group                    group
//	registry.config  set a subject's compatibility level        subject, compatibility
//	sql              run SQL against the database              sql
//	go               run a registered operation of internal/ops op, args
//	service.pause    stop a service from being started          service
//	service.resume   allow a paused service to start again      service
//
// Steps run after migrations unless they say `phase: pre`, which runs them before the migrations
// of the same deploy. Steps applied in production are pruned from the tree after the release that
// applied them; their numbers stay taken (streamctl ops list).
package ledger

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// Dir is where the steps live.
const Dir = "deploy/ops"

// Kinds of step.
var Kinds = map[string]bool{
	"topic.config": true, "topic.delete": true, "group.seek": true, "group.delete": true,
	"registry.config": true, "sql": true, "go": true, "service.pause": true, "service.resume": true,
}

var fileName = regexp.MustCompile(`^([0-9]{4})_([a-z0-9_]+)\.yaml$`)

// Step is one ops step.
type Step struct {
	Number      int                        `yaml:"-"`
	Name        string                     `yaml:"-"` // e.g. 0042_dedupe_refunds
	Path        string                     `yaml:"-"`
	Checksum    string                     `yaml:"-"`
	Kind        string                     `yaml:"kind"`
	Phase       string                     `yaml:"phase,omitempty"`
	Description string                     `yaml:"description"`
	Topic       string                     `yaml:"topic,omitempty"`
	Topics      []string                   `yaml:"topics,omitempty"`
	Configs     map[string]string          `yaml:"configs,omitempty"`
	Group       string                     `yaml:"group,omitempty"`
	ToTime      string                     `yaml:"to_time,omitempty"`
	ToOffsets   map[string]map[int32]int64 `yaml:"to_offsets,omitempty"`
	To          string                     `yaml:"to,omitempty"`
	Subject     string                     `yaml:"subject,omitempty"`
	Compat      string                     `yaml:"compatibility,omitempty"`
	SQL         string                     `yaml:"sql,omitempty"`
	Op          string                     `yaml:"op,omitempty"`
	Args        []string                   `yaml:"args,omitempty"`
	Service     string                     `yaml:"service,omitempty"`
}

// IsPre reports whether the step runs before migrations.
func (s Step) IsPre() bool { return s.Phase == "pre" }

// PhaseName is "pre" or "post".
func (s Step) PhaseName() string {
	if s.IsPre() {
		return "pre"
	}
	return "post"
}

// SeekTime is a group.seek's to_time.
func (s Step) SeekTime() (time.Time, error) { return time.Parse(time.RFC3339, s.ToTime) }

// Load reads and checks every step of the repository at root, in number order.
func Load(root string) ([]Step, error) {
	entries, err := os.ReadDir(filepath.Join(root, Dir))
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var out []Step
	seen := map[int]string{}
	for _, e := range entries {
		if e.IsDir() || e.Name() == ".keep" || strings.HasPrefix(e.Name(), "README") {
			continue
		}
		m := fileName.FindStringSubmatch(e.Name())
		if m == nil {
			return nil, fmt.Errorf("%s/%s: a step is NNNN_<name>.yaml (lower case, digits, underscores)", Dir, e.Name())
		}
		n, _ := strconv.Atoi(m[1])
		if prev, dup := seen[n]; dup {
			return nil, fmt.Errorf("%s: %s and %s have the same number", Dir, prev, e.Name())
		}
		seen[n] = e.Name()
		rel := filepath.Join(Dir, e.Name())
		data, err := os.ReadFile(filepath.Join(root, rel))
		if err != nil {
			return nil, err
		}
		var s Step
		dec := yaml.NewDecoder(strings.NewReader(string(data)))
		dec.KnownFields(true)
		if err := dec.Decode(&s); err != nil {
			return nil, fmt.Errorf("%s: %w", rel, err)
		}
		s.Number, s.Name, s.Path = n, strings.TrimSuffix(e.Name(), ".yaml"), rel
		sum := sha256.Sum256(data)
		s.Checksum = hex.EncodeToString(sum[:])
		if err := s.check(); err != nil {
			return nil, fmt.Errorf("%s: %w", rel, err)
		}
		out = append(out, s)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Number < out[j].Number })
	return out, nil
}

func (s Step) check() error {
	if !Kinds[s.Kind] {
		return fmt.Errorf("unknown kind %q", s.Kind)
	}
	if s.Phase != "" && s.Phase != "pre" && s.Phase != "post" {
		return fmt.Errorf("phase must be pre or post, not %q", s.Phase)
	}
	if strings.TrimSpace(s.Description) == "" {
		return fmt.Errorf("a step needs a description")
	}
	need := func(ok bool, what string) error {
		if !ok {
			return fmt.Errorf("a %s step needs %s", s.Kind, what)
		}
		return nil
	}
	switch s.Kind {
	case "topic.config":
		return need(s.Topic != "" && len(s.Configs) > 0, "topic and configs")
	case "topic.delete":
		return need(s.Topic != "", "topic")
	case "group.seek":
		if err := need(s.Group != "" && len(s.Topics) > 0, "group and topics"); err != nil {
			return err
		}
		set := 0
		for _, v := range []bool{s.ToTime != "", len(s.ToOffsets) > 0, s.To != ""} {
			if v {
				set++
			}
		}
		if set != 1 {
			return fmt.Errorf("a group.seek step needs exactly one of to_time, to_offsets, to")
		}
		if s.ToTime != "" {
			if _, err := s.SeekTime(); err != nil {
				return fmt.Errorf("to_time: %w", err)
			}
		}
		if s.To != "" && s.To != "earliest" && s.To != "latest" {
			return fmt.Errorf("to must be earliest or latest")
		}
	case "group.delete":
		return need(s.Group != "", "group")
	case "registry.config":
		return need(s.Subject != "" && s.Compat != "", "subject and compatibility")
	case "sql":
		return need(strings.TrimSpace(s.SQL) != "", "sql")
	case "go":
		return need(s.Op != "", "op")
	case "service.pause", "service.resume":
		return need(s.Service != "", "service")
	}
	return nil
}

// Applied is a row of ops_applied.
type Applied struct {
	Number      int
	Name        string
	Kind        string
	Phase       string
	Description string
	Checksum    string
	AppliedAt   time.Time
	AppliedBy   string
}

// RefusalError is a step the ledger refuses to run.
type RefusalError struct{ Msg string }

func (e *RefusalError) Error() string { return e.Msg }

// Pending returns the steps of the tree not yet applied, in order, or a refusal: a step whose
// number an applied step of another name has, a step numbered at or below the highest applied
// step, or an applied step whose file changed.
func Pending(steps []Step, applied []Applied) ([]Step, error) {
	byNumber := map[int]Applied{}
	highest := Applied{}
	for _, a := range applied {
		byNumber[a.Number] = a
		if a.Number > highest.Number {
			highest = a
		}
	}
	var out []Step
	for _, s := range steps {
		if a, ok := byNumber[s.Number]; ok {
			if a.Name != s.Name {
				return nil, &RefusalError{fmt.Sprintf("deploy: ops step %s: number %04d already used by applied step %s (streamctl ops list)", s.Name, s.Number, a.Name)}
			}
			if a.Checksum != "" && a.Checksum != s.Checksum {
				return nil, &RefusalError{fmt.Sprintf("deploy: ops step %s was applied on %s and its file has changed since; applied steps are never edited", s.Name, a.AppliedAt.UTC().Format(time.DateOnly))}
			}
			continue
		}
		if s.Number <= highest.Number {
			return nil, &RefusalError{fmt.Sprintf("deploy: ops step %s: number %04d is at or below the highest applied step %s (streamctl ops list)", s.Name, s.Number, highest.Name)}
		}
		out = append(out, s)
	}
	return out, nil
}

// Filter returns the steps of one phase.
func Filter(steps []Step, pre bool) []Step {
	var out []Step
	for _, s := range steps {
		if s.IsPre() == pre {
			out = append(out, s)
		}
	}
	return out
}
