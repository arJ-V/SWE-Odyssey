package console

import (
	"context"
	"fmt"
	"time"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// Plan is a plan tenants are on. Its weight is its tenants' dispatch weight (ADR 0002).
type Plan struct {
	Name        string
	Weight      int
	Description string
	CreatedAt   time.Time
}

// ListPlans lists the plans of this system, by name.
func ListPlans(ctx context.Context, q store.Querier) ([]Plan, error) {
	rows, err := q.Query(ctx, `SELECT name, weight, description, created_at FROM plans ORDER BY name`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Plan
	for rows.Next() {
		var p Plan
		if err := rows.Scan(&p.Name, &p.Weight, &p.Description, &p.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	return out, rows.Err()
}

// GetPlan reads one plan.
func GetPlan(ctx context.Context, q store.Querier, name string) (Plan, error) {
	var p Plan
	err := q.QueryRow(ctx, `SELECT name, weight, description, created_at FROM plans WHERE name = $1`, name).
		Scan(&p.Name, &p.Weight, &p.Description, &p.CreatedAt)
	return p, notFound(err)
}

// CreatePlan adds a plan. Plans are never renamed or removed: tenants refer to them by name.
func CreatePlan(ctx context.Context, tx *store.Tx, p Plan) (Plan, error) {
	if !planName.MatchString(p.Name) {
		return Plan{}, fmt.Errorf("plan name %q: lower-case letters, digits and _", p.Name)
	}
	if p.Weight <= 0 {
		return Plan{}, fmt.Errorf("plan %s: the weight is a positive number", p.Name)
	}
	p.CreatedAt = clock.Now()
	if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ($1, $2, $3, $4)`,
		p.Name, p.Weight, p.Description, p.CreatedAt); err != nil {
		return Plan{}, err
	}
	return p, tx.Emit(ctx, "plan.created", store.Change{Aggregate: "plan", ID: p.Name,
		Data: map[string]any{"weight": p.Weight, "description": p.Description}})
}

// DescribePlan changes a plan's description. A plan's weight does not change: every tenant's quota
// was set from it when the tenant was made (ADR 0002), so a new weight would only apply to tenants
// made afterwards, silently. A plan with another weight is a new plan.
func DescribePlan(ctx context.Context, tx *store.Tx, name, description string) (Plan, error) {
	if len(description) > 500 {
		return Plan{}, fmt.Errorf("plan %s: the description is at most 500 characters", name)
	}
	tag, err := tx.Exec(ctx, `UPDATE plans SET description = $2 WHERE name = $1`, name, description)
	if err != nil {
		return Plan{}, err
	}
	if tag.RowsAffected() == 0 {
		return Plan{}, ErrNotFound
	}
	p, err := GetPlan(ctx, tx, name)
	if err != nil {
		return Plan{}, err
	}
	return p, tx.Emit(ctx, "plan.updated", store.Change{Aggregate: "plan", ID: name,
		Data: map[string]any{"description": description}})
}
