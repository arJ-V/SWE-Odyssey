package deploy

import (
	"context"
	"errors"
	"fmt"
	"sort"

	"github.com/jackc/pgx/v5"
	"github.com/twmb/franz-go/pkg/kadm"

	"streamyard/pkg/dlq"
	"streamyard/pkg/ledger"
	"streamyard/pkg/topics"
)

// Topics applies topics/topics.yaml (ADR 0001, 0008):
//
//   - a topic this team owns (managed, the default) is created with its partitions and configs if
//     it is missing, and its configs are set to the declared ones if they differ; its partition
//     count is never changed by a deploy;
//   - a topic another team owns (managed: false, with an owner) must exist; it is never created,
//     altered or deleted;
//   - a topic the cluster's owner records show as another team's cannot be declared managed;
//   - a topic of ours that is neither declared nor retired is refused, and so is a retired topic
//     that still exists unless a pending ops step deletes it.
func (e *Env) Topics(ctx context.Context) error {
	cat, err := topics.Load(e.Root)
	if err != nil {
		return fmt.Errorf("deploy: topics: %w", err)
	}
	owners, err := e.owners(ctx)
	if err != nil {
		return err
	}
	live, err := e.Admin.ListTopics(ctx)
	if err != nil {
		return fmt.Errorf("deploy: topics: %w", err)
	}
	deleting, err := e.pendingDeletes(ctx)
	if err != nil {
		return err
	}
	for _, spec := range cat.Topics {
		name := topics.Topic(spec.Name)
		owner := owners[spec.Name]
		if !spec.IsManaged() {
			if !live.Has(name) {
				return fmt.Errorf("deploy: topics: %s is managed by %s and does not exist; it is theirs to create", spec.Name, spec.Owner)
			}
			e.say("topics: %s (managed by %s): present, %d partitions", spec.Name, spec.Owner, len(live[name].Partitions))
			continue
		}
		if owner != "" && owner != Team {
			return fmt.Errorf("deploy: topics: %s is managed by %s; declare managed: false", spec.Name, owner)
		}
		configs := cat.EffectiveConfigs(spec)
		if !live.Has(name) {
			if err := e.createTopic(ctx, name, spec.Partitions, configs); err != nil {
				return err
			}
			if err := e.setOwner(ctx, spec.Name, Team); err != nil {
				return err
			}
			e.say("topics: created %s (%d partitions)", name, spec.Partitions)
			continue
		}
		if got := int32(len(live[name].Partitions)); got != spec.Partitions {
			return fmt.Errorf("deploy: topics: %s has %d partitions, topics.yaml says %d; a deploy never repartitions a topic", spec.Name, got, spec.Partitions)
		}
		if err := e.alignConfigs(ctx, name, configs); err != nil {
			return err
		}
		if owner == "" {
			if err := e.setOwner(ctx, spec.Name, Team); err != nil {
				return err
			}
		}
	}
	// Dead-letter topics of the registered groups (deploy/dlq.yaml): one partition each, kept
	// forever, retired or not.
	reg, err := dlq.LoadRegistry(e.Root)
	if err != nil {
		return fmt.Errorf("deploy: topics: %w", err)
	}
	for _, entry := range reg.Topics {
		name := topics.DLQ(entry.Group)
		if live.Has(name) {
			continue
		}
		if entry.Retired {
			return fmt.Errorf("deploy: topics: %s is registered as retired in deploy/dlq.yaml but does not exist", name)
		}
		if err := e.createTopic(ctx, name, 1, cat.Defaults); err != nil {
			return err
		}
		if err := e.setOwner(ctx, topics.Strip(name), Team); err != nil {
			return err
		}
		e.say("topics: created %s", name)
	}
	// Our topics that the catalog no longer declares.
	var ours []string
	for t, o := range owners {
		if o == Team {
			ours = append(ours, t)
		}
	}
	sort.Strings(ours)
	for _, t := range ours {
		if _, declared := cat.Lookup(t); declared || topics.IsDLQ(t) {
			continue
		}
		if !live.Has(topics.Topic(t)) {
			continue
		}
		if cat.IsRetired(t) {
			if deleting[t] {
				continue
			}
			return fmt.Errorf("deploy: topics: %s is retired in topics.yaml but still exists, and no pending ops step deletes it", t)
		}
		return fmt.Errorf("deploy: topics: %s exists and is ours, but topics.yaml neither declares nor retires it", t)
	}
	return nil
}

func (e *Env) createTopic(ctx context.Context, name string, partitions int32, configs map[string]string) error {
	cfg := map[string]*string{}
	for k, v := range configs {
		v := v
		cfg[k] = &v
	}
	resp, err := e.Admin.CreateTopic(ctx, partitions, 1, cfg, name)
	if err == nil {
		err = resp.Err
	}
	if err != nil {
		return fmt.Errorf("deploy: topics: creating %s: %w", name, err)
	}
	return nil
}

func (e *Env) alignConfigs(ctx context.Context, name string, want map[string]string) error {
	described, err := e.Admin.DescribeTopicConfigs(ctx, name)
	if err != nil {
		return fmt.Errorf("deploy: topics: %s: %w", name, err)
	}
	rc, err := described.On(name, nil)
	if err != nil {
		return fmt.Errorf("deploy: topics: %s: %w", name, err)
	}
	have := map[string]string{}
	for _, c := range rc.Configs {
		if c.Value != nil {
			have[c.Key] = *c.Value
		}
	}
	var alter []kadm.AlterConfig
	keys := make([]string, 0, len(want))
	for k := range want {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		if have[k] != want[k] {
			v := want[k]
			alter = append(alter, kadm.AlterConfig{Op: kadm.SetConfig, Name: k, Value: &v})
		}
	}
	if len(alter) == 0 {
		return nil
	}
	resps, err := e.Admin.AlterTopicConfigs(ctx, alter, name)
	if err == nil {
		for _, r := range resps {
			if r.Err != nil {
				err = r.Err
			}
		}
	}
	if err != nil {
		return fmt.Errorf("deploy: topics: setting configs of %s: %w", name, err)
	}
	for _, a := range alter {
		e.say("topics: %s: %s = %s", name, a.Name, *a.Value)
	}
	return nil
}

// owners reads topic_owners (logical names).
func (e *Env) owners(ctx context.Context) (map[string]string, error) {
	rows, err := e.Pool.Query(ctx, `SELECT topic, owner FROM topic_owners`)
	if err != nil {
		return nil, fmt.Errorf("deploy: topics: %w", err)
	}
	defer rows.Close()
	out := map[string]string{}
	for rows.Next() {
		var t, o string
		if err := rows.Scan(&t, &o); err != nil {
			return nil, err
		}
		out[t] = o
	}
	return out, rows.Err()
}

func (e *Env) setOwner(ctx context.Context, topic, owner string) error {
	_, err := e.Pool.Exec(ctx, `INSERT INTO topic_owners (topic, owner) VALUES ($1, $2)
ON CONFLICT (topic) DO UPDATE SET owner = EXCLUDED.owner`, topic, owner)
	return err
}

// pendingDeletes lists the topics pending topic.delete steps delete.
func (e *Env) pendingDeletes(ctx context.Context) (map[string]bool, error) {
	pending, err := e.pendingSteps(ctx)
	if err != nil {
		var re *ledger.RefusalError
		if errors.As(err, &re) {
			return map[string]bool{}, nil // the ops component reports it
		}
		return nil, err
	}
	out := map[string]bool{}
	for _, s := range pending {
		if s.Kind == "topic.delete" {
			out[s.Topic] = true
		}
	}
	return out, nil
}

// appliedSteps reads ops_applied.
func (e *Env) appliedSteps(ctx context.Context) ([]ledger.Applied, error) {
	rows, err := e.Pool.Query(ctx, `SELECT number, name, kind, phase, description, checksum, applied_at, applied_by
FROM ops_applied ORDER BY number`)
	if err != nil {
		return nil, fmt.Errorf("deploy: ops: %w", err)
	}
	return pgx.CollectRows(rows, func(r pgx.CollectableRow) (ledger.Applied, error) {
		var a ledger.Applied
		err := r.Scan(&a.Number, &a.Name, &a.Kind, &a.Phase, &a.Description, &a.Checksum, &a.AppliedAt, &a.AppliedBy)
		return a, err
	})
}

func (e *Env) pendingSteps(ctx context.Context) ([]ledger.Step, error) {
	steps, err := ledger.Load(e.Root)
	if err != nil {
		return nil, fmt.Errorf("deploy: ops: %w", err)
	}
	applied, err := e.appliedSteps(ctx)
	if err != nil {
		return nil, err
	}
	return ledger.Pending(steps, applied)
}
