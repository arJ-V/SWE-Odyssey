package console

import (
	"context"
	"encoding/csv"
	"fmt"
	"io"
	"sort"
	"strconv"
	"strings"

	"relaybox.invalid/relay/internal/store"
)

// Quotas in bulk: account managers keep contract terms in a spreadsheet, and onboarding a batch of
// contracts is an export, an edit and an import. `relayctl quotas export` writes every tenant's quota
// as CSV; `relayctl quotas import FILE` shows what would change, and with --apply makes the changes
// through the console in one transaction, each recorded with its note.
//
// A weight that differs from the tenant's plan's must say why (the contract) in its note.

// QuotaColumns is the CSV header.
var QuotaColumns = []string{"tenant", "plan", "weight", "max_in_flight", "note"}

// QuotaRow is one row of a quota CSV.
type QuotaRow struct {
	Line        int
	Tenant      string
	Plan        string // informational; not changed by an import
	Weight      int
	MaxInFlight int
	Note        string
}

// WriteQuotaCSV writes quotas (tenants without a quota row are written with their plan's weight and an
// empty note, so an import can create their rows).
func WriteQuotaCSV(w io.Writer, quotas []Quota, planWeights map[string]int) error {
	cw := csv.NewWriter(w)
	if err := cw.Write(QuotaColumns); err != nil {
		return err
	}
	for _, q := range quotas {
		weight, max := q.Weight, q.MaxInFlight
		if !q.HasQuota {
			weight, max = planWeights[q.Plan], 500
		}
		if err := cw.Write([]string{q.TenantID, q.Plan, strconv.Itoa(weight), strconv.Itoa(max), q.Note}); err != nil {
			return err
		}
	}
	cw.Flush()
	return cw.Error()
}

// ReadQuotaCSV reads a quota CSV. It refuses a file whose header is not QuotaColumns, a tenant listed
// twice, and numbers that are not positive.
func ReadQuotaCSV(r io.Reader) ([]QuotaRow, error) {
	cr := csv.NewReader(r)
	cr.FieldsPerRecord = len(QuotaColumns)
	head, err := cr.Read()
	if err != nil {
		return nil, fmt.Errorf("header: %w", err)
	}
	if strings.Join(head, ",") != strings.Join(QuotaColumns, ",") {
		return nil, fmt.Errorf("header %q: want %q", strings.Join(head, ","), strings.Join(QuotaColumns, ","))
	}
	var out []QuotaRow
	seen := map[string]int{}
	for line := 2; ; line++ {
		rec, err := cr.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("line %d: %w", line, err)
		}
		row := QuotaRow{Line: line, Tenant: strings.TrimSpace(rec[0]), Plan: strings.TrimSpace(rec[1]),
			Note: strings.TrimSpace(rec[4])}
		if row.Tenant == "" {
			return nil, fmt.Errorf("line %d: no tenant", line)
		}
		if prev, ok := seen[row.Tenant]; ok {
			return nil, fmt.Errorf("line %d: tenant %s is also on line %d", line, row.Tenant, prev)
		}
		seen[row.Tenant] = line
		if row.Weight, err = strconv.Atoi(strings.TrimSpace(rec[2])); err != nil || row.Weight <= 0 {
			return nil, fmt.Errorf("line %d: weight %q is not a positive number", line, rec[2])
		}
		if row.MaxInFlight, err = strconv.Atoi(strings.TrimSpace(rec[3])); err != nil || row.MaxInFlight <= 0 {
			return nil, fmt.Errorf("line %d: max_in_flight %q is not a positive number", line, rec[3])
		}
		out = append(out, row)
	}
	return out, nil
}

// QuotaChange is one difference between a CSV row and the system.
type QuotaChange struct {
	Row     QuotaRow
	Current Quota
	// What changes.
	Weight, MaxInFlight, Note, Create bool
}

// String is one line of `relayctl quotas import`'s plan.
func (c QuotaChange) String() string {
	if c.Create {
		return fmt.Sprintf("%-20s create: weight %d, max in flight %d (%s)", c.Row.Tenant, c.Row.Weight, c.Row.MaxInFlight, c.Row.Note)
	}
	var parts []string
	if c.Weight {
		parts = append(parts, fmt.Sprintf("weight %d -> %d", c.Current.Weight, c.Row.Weight))
	}
	if c.MaxInFlight {
		parts = append(parts, fmt.Sprintf("max in flight %d -> %d", c.Current.MaxInFlight, c.Row.MaxInFlight))
	}
	if c.Note {
		parts = append(parts, fmt.Sprintf("note %q -> %q", c.Current.Note, c.Row.Note))
	}
	return fmt.Sprintf("%-20s %s", c.Row.Tenant, strings.Join(parts, ", "))
}

// DiffQuotas compares rows with the system's quotas. Tenants the file does not list are left alone. It
// refuses rows for unknown tenants, a plan column that is not the tenant's plan (a row pasted on the
// wrong line), and a weight other than the plan's without a note.
func DiffQuotas(rows []QuotaRow, quotas []Quota, planWeights map[string]int) ([]QuotaChange, error) {
	byTenant := map[string]Quota{}
	for _, q := range quotas {
		byTenant[q.TenantID] = q
	}
	var changes []QuotaChange
	var problems []string
	for _, r := range rows {
		cur, ok := byTenant[r.Tenant]
		if !ok {
			problems = append(problems, fmt.Sprintf("line %d: no tenant %s", r.Line, r.Tenant))
			continue
		}
		if r.Plan != "" && r.Plan != cur.Plan {
			problems = append(problems, fmt.Sprintf("line %d: %s is on plan %s, not %s", r.Line, r.Tenant, cur.Plan, r.Plan))
			continue
		}
		if r.Weight != planWeights[cur.Plan] && r.Note == "" {
			problems = append(problems, fmt.Sprintf("line %d: %s's weight %d is not its plan's (%d): say why in the note",
				r.Line, r.Tenant, r.Weight, planWeights[cur.Plan]))
			continue
		}
		c := QuotaChange{Row: r, Current: cur}
		if !cur.HasQuota {
			c.Create = true
		} else {
			c.Weight = r.Weight != cur.Weight
			c.MaxInFlight = r.MaxInFlight != cur.MaxInFlight
			c.Note = r.Note != cur.Note
		}
		if c.Create || c.Weight || c.MaxInFlight || c.Note {
			changes = append(changes, c)
		}
	}
	if len(problems) > 0 {
		return nil, fmt.Errorf("%s", strings.Join(problems, "\n"))
	}
	sort.Slice(changes, func(i, j int) bool { return changes[i].Row.Tenant < changes[j].Row.Tenant })
	return changes, nil
}

// ApplyQuotaChanges makes the changes through the console, in tx.
func ApplyQuotaChanges(ctx context.Context, tx *store.Tx, changes []QuotaChange) error {
	for _, c := range changes {
		if _, err := SetQuotaNoted(ctx, tx, c.Row.Tenant, c.Row.Weight, c.Row.MaxInFlight, c.Row.Note); err != nil {
			return fmt.Errorf("%s: %w", c.Row.Tenant, err)
		}
	}
	return nil
}

// PlanWeights is every plan's weight by name.
func PlanWeights(ctx context.Context, q store.Querier) (map[string]int, error) {
	plans, err := ListPlans(ctx, q)
	if err != nil {
		return nil, err
	}
	out := make(map[string]int, len(plans))
	for _, p := range plans {
		out[p.Name] = p.Weight
	}
	return out, nil
}
