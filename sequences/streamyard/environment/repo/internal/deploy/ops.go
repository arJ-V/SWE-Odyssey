package deploy

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"

	"github.com/jackc/pgx/v5"
	"github.com/twmb/franz-go/pkg/kadm"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/ledger"
	"streamyard/pkg/topics"
)

// Ops applies the pending post-phase ops steps in number order. A pre-phase step that is still
// pending (a deploy that skipped migrate) runs here first.
func (e *Env) Ops(ctx context.Context) error {
	steps, err := e.pendingSteps(ctx)
	if err != nil {
		return err
	}
	if len(steps) == 0 {
		e.say("ops: nothing pending")
		return nil
	}
	for _, s := range steps {
		if err := e.applyStep(ctx, s); err != nil {
			return err
		}
	}
	return nil
}

// applyStep runs one step and records it in ops_applied.
func (e *Env) applyStep(ctx context.Context, s ledger.Step) error {
	record := func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO ops_applied (number, name, kind, phase, description, checksum)
VALUES ($1, $2, $3, $4, $5, $6)`, s.Number, s.Name, s.Kind, s.PhaseName(), s.Description, s.Checksum)
		return err
	}
	var err error
	switch s.Kind {
	case "sql":
		err = pgxTx(ctx, e, func(tx pgx.Tx) error {
			if _, err := tx.Exec(ctx, s.SQL); err != nil {
				return err
			}
			return record(tx)
		})
	case "service.pause", "service.resume":
		paused := s.Kind == "service.pause"
		err = pgxTx(ctx, e, func(tx pgx.Tx) error {
			if _, err := tx.Exec(ctx, `INSERT INTO service_state (service, paused, changed_by) VALUES ($1, $2, $3)
ON CONFLICT (service) DO UPDATE SET paused = EXCLUDED.paused, changed_by = EXCLUDED.changed_by, changed_at = now()`,
				s.Service, paused, s.Name); err != nil {
				return err
			}
			return record(tx)
		})
	default:
		if err = e.live(ctx, s); err == nil {
			err = pgxTx(ctx, e, record)
		}
	}
	if err != nil {
		return fmt.Errorf("deploy: ops step %s (%s): %w", s.Name, s.Kind, err)
	}
	e.say("ops: applied %s (%s, %s)", s.Name, s.Kind, s.PhaseName())
	return nil
}

// live runs a step that changes Kafka, the registry, or runs an operation.
func (e *Env) live(ctx context.Context, s ledger.Step) error {
	switch s.Kind {
	case "topic.config":
		var alter []kadm.AlterConfig
		keys := make([]string, 0, len(s.Configs))
		for k := range s.Configs {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			v := s.Configs[k]
			alter = append(alter, kadm.AlterConfig{Op: kadm.SetConfig, Name: k, Value: &v})
		}
		resps, err := e.Admin.AlterTopicConfigs(ctx, alter, topics.Topic(s.Topic))
		if err != nil {
			return err
		}
		for _, r := range resps {
			if r.Err != nil {
				return r.Err
			}
		}
		return nil
	case "topic.delete":
		resps, err := e.Admin.DeleteTopics(ctx, topics.Topic(s.Topic))
		if err != nil {
			return err
		}
		for _, r := range resps {
			if r.Err != nil {
				return r.Err
			}
		}
		_, err = e.Pool.Exec(ctx, `DELETE FROM topic_owners WHERE topic = $1`, s.Topic)
		return err
	case "group.seek":
		return e.seek(ctx, s)
	case "group.delete":
		resps, err := e.Admin.DeleteGroups(ctx, topics.Group(s.Group))
		if err != nil {
			return err
		}
		for _, r := range resps {
			if r.Err != nil {
				return r.Err
			}
		}
		return nil
	case "registry.config":
		return e.Registry.SetCompatibility(ctx, topics.Subject(s.Subject), s.Compat)
	case "go":
		return e.runOp(ctx, s)
	}
	return fmt.Errorf("unknown kind %s", s.Kind)
}

// seek moves an empty group's committed offsets.
func (e *Env) seek(ctx context.Context, s ledger.Step) error {
	group := topics.Group(s.Group)
	described, err := e.Admin.DescribeGroups(ctx, group)
	if err != nil {
		return err
	}
	if g, ok := described[group]; ok && len(g.Members) > 0 {
		return fmt.Errorf("group %s has %d active member(s); stop its service before moving its offsets", group, len(g.Members))
	}
	offs := kadm.Offsets{}
	for _, t := range s.Topics {
		name := topics.Topic(t)
		var at map[int32]int64
		switch {
		case s.ToTime != "":
			when, _ := s.SeekTime()
			at, err = kafkax.OffsetsAt(ctx, e.Admin, name, when)
		case s.To == "earliest":
			var starts kadm.ListedOffsets
			starts, err = e.Admin.ListStartOffsets(ctx, name)
			at = map[int32]int64{}
			starts.Each(func(o kadm.ListedOffset) { at[o.Partition] = o.Offset })
		case s.To == "latest":
			var ends map[string]map[int32]int64
			ends, err = kafkax.EndOffsets(ctx, e.Admin, name)
			at = ends[name]
		default:
			at = s.ToOffsets[t]
		}
		if err != nil {
			return err
		}
		for p, o := range at {
			offs.Add(kadm.Offset{Topic: name, Partition: p, At: o, LeaderEpoch: -1, Metadata: s.Name})
		}
	}
	resp, err := e.Admin.CommitOffsets(ctx, group, offs)
	if err != nil {
		return err
	}
	return resp.Error()
}

// runOp runs a registered operation through the tree's own sy-ops.
func (e *Env) runOp(ctx context.Context, s ledger.Step) error {
	bin := filepath.Join(e.Root, "build", "sy-ops")
	build := exec.CommandContext(ctx, "go", "build", "-o", bin, "./cmd/sy-ops")
	build.Dir = e.Root
	build.Stdout, build.Stderr = e.Out, e.Out
	if err := build.Run(); err != nil {
		return fmt.Errorf("building sy-ops: %w", err)
	}
	cmd := exec.CommandContext(ctx, bin, append([]string{s.Op}, s.Args...)...)
	cmd.Dir = e.Root
	cmd.Env = append(os.Environ(), "SY_REPO="+e.Root, "SY_OPS_STEP="+s.Name)
	cmd.Stdout, cmd.Stderr = e.Out, e.Out
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("sy-ops %s: %w", s.Op, err)
	}
	return nil
}
