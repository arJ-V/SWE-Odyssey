package dispatch

// fairQueue is deficit round robin across send cycles (ADR 0002). Every cycle each tenant with
// due work earns quantum × weight, its weight coming from its tenant_quotas row, and may
// dispatch up to what it has earned; what it does not use it keeps (up to four cycles' worth)
// while it still has due work. The tenant that goes first rotates, so no tenant is always first
// to the process's in-flight capacity.
type fairQueue struct {
	deficit map[string]int
	start   int
}

type tenantWeight struct {
	Tenant    string
	Weight    int
	Expedited bool // its expedite lane is open (ADR 0014)
}

type grant struct {
	Tenant string
	N      int
}

func newFairQueue() *fairQueue {
	return &fairQueue{deficit: map[string]int{}}
}

// Plan grants this cycle's claims to the tenants with due work, within capacity.
func (q *fairQueue) Plan(due []tenantWeight, capacity, quantum int) []grant {
	active := map[string]bool{}
	for _, t := range due {
		active[t.Tenant] = true
	}
	for tenant := range q.deficit {
		if !active[tenant] {
			delete(q.deficit, tenant)
		}
	}
	if len(due) == 0 {
		return nil
	}
	first := q.start % len(due)
	q.start++
	var grants []grant
	left := capacity
	for i := range due {
		t := due[(first+i)%len(due)]
		earned := q.deficit[t.Tenant] + quantum*t.Weight
		if limit := 4 * quantum * t.Weight; earned > limit {
			earned = limit
		}
		q.deficit[t.Tenant] = earned
		n := earned
		if n > left {
			n = left
		}
		if n > 0 {
			grants = append(grants, grant{Tenant: t.Tenant, N: n})
			left -= n
		}
	}
	return grants
}

// Settle charges a tenant for what it dispatched.
func (q *fairQueue) Settle(tenant string, dispatched int) {
	q.deficit[tenant] -= dispatched
	if q.deficit[tenant] < 0 {
		q.deficit[tenant] = 0
	}
}
