package consumetest

import (
	"context"
	"sync"
	"testing"
	"time"

	"streamyard/pkg/consume"
	"streamyard/pkg/topics"
)

// Member is one running member of a consumer group, started by StartMember.
type Member struct {
	Name string

	stop    func()
	stopped chan struct{}
	once    sync.Once
}

// Stop stops the member (a graceful shutdown: revoke, finish the record in hand, commit) and
// waits for it.
func (m *Member) Stop() {
	m.once.Do(func() {
		m.stop()
		close(m.stopped)
	})
}

// Stopped is closed once Stop has returned.
func (m *Member) Stopped() <-chan struct{} { return m.stopped }

// StartMember runs one member of a group with consume.Run, under a name for the test's logs.
// Starting a second member with the same group while the first is inside a handler is how a
// deploy with two replicas, or a replica restarting next to an old one, behaves: the group
// rebalances, the first member's revoked partitions finish the record in hand and commit, and
// the second member starts where they stopped.
func (c *Cluster) StartMember(t testing.TB, name string, cfg consume.Config, h consume.Handler) *Member {
	t.Helper()
	m := &Member{Name: name, stopped: make(chan struct{})}
	m.stop = c.Start(t, cfg, h)
	t.Cleanup(m.Stop)
	return m
}

// Rebalance starts a second member of cfg's group while handlers of the first are held at
// gate, waits until the group has two members, then opens the gate. It returns the new member.
// The handler h is shared: give the first member the same one.
func (c *Cluster) Rebalance(t testing.TB, gate *Gate, cfg consume.Config, h consume.Handler, timeout time.Duration) *Member {
	t.Helper()
	m := c.StartMember(t, "second", cfg, h)
	group := groupName(cfg)
	c.WaitMembers(t, group, 2, timeout)
	gate.Open()
	return m
}

// RunFor runs a consumer loop until its context is done or d has passed, and returns its error.
// It is for loops that end on their own (Bootstrap's read phase, a drain).
func RunFor(d time.Duration, run func(ctx context.Context) error) error {
	ctx, cancel := context.WithTimeout(context.Background(), d)
	defer cancel()
	return run(ctx)
}

// groupName is the group of cfg as the cluster knows it (in the current namespace).
func groupName(cfg consume.Config) string { return topics.Group(cfg.Group) }
