package finance

// One export of a day at a time (ADR 0021). Two exports of a day at once are two valid runs, but
// the later run_at may not be the one that read the later state, and finance takes the latest run
// of a day. ExportLocked holds the day's advisory lock while it exports; a second export of the
// same day waits for the first, up to a limit, and then says who holds it.

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/pkg/eventtime"
	"streamyard/pkg/pg"
	"streamyard/pkg/stores"
	"streamyard/pkg/topics"
)

// LockWait is how long an export waits for another export of its day.
const LockWait = 2 * time.Minute

// LockName is the advisory lock of a day's export, in the process's namespace (a sandbox's
// exports never wait for the deployed environment's).
func LockName(day eventtime.Day) string {
	ns := topics.Namespace()
	if ns == "" {
		ns = "main"
	}
	return fmt.Sprintf("finance-export/%s/%s", ns, day)
}

// ExportLocked is Export holding the day's lock. The pool needs a connection for the lock beside
// the ones Export uses.
func ExportLocked(ctx context.Context, pool *pgxpool.Pool, dir *stores.Directory, day eventtime.Day, outDir string, wait time.Duration) (*Run, error) {
	var run *Run
	err := pg.WithLock(ctx, pool, LockName(day), wait, func(ctx context.Context) error {
		var err error
		run, err = Export(ctx, pool, dir, day, outDir)
		return err
	})
	if errors.Is(err, pg.ErrLocked) {
		if h, herr := pg.Holder(ctx, pool, LockName(day)); herr == nil && h != nil {
			since := "an unknown time"
			if h.Since != nil {
				since = h.Since.UTC().Format(time.RFC3339)
			}
			return nil, fmt.Errorf("another export of %s is running (pid %d, %s, since %s): %w", day, h.PID, h.Application, since, err)
		}
	}
	return run, err
}
