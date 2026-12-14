package streamctl

import (
	"context"
	"time"

	"streamyard/internal/verifysink"
	"streamyard/pkg/pg"
	"streamyard/pkg/registry"
	"streamyard/pkg/stores"

	"streamyard/pkg/codec"
)

func init() {
	register("verify-sink", "compare a sink's table with its topic: verify-sink SPEC [--from T --to T]", runVerifySink)
}

func runVerifySink(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("verify-sink")
	from := fs.String("from", "", "broker time to start at (RFC 3339)")
	to := fs.String("to", "", "broker time to stop at (RFC 3339); default: the group's committed offsets")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 1 {
		names, _ := verifysink.Names()
		return usage("usage: streamctl verify-sink SPEC (specs: %v)", names)
	}
	spec, err := verifysink.LoadSpec(pos[0])
	if err != nil {
		return err
	}
	var opts verifysink.Options
	for _, x := range []struct {
		v   string
		dst *time.Time
	}{{*from, &opts.From}, {*to, &opts.To}} {
		if x.v != "" {
			t, err := time.Parse(time.RFC3339, x.v)
			if err != nil {
				return usage("%v", err)
			}
			*x.dst = t
		}
	}
	pool, err := pg.Open(ctx, 2)
	if err != nil {
		return err
	}
	defer pool.Close()
	dir, err := stores.Load(ctx, pool)
	if err != nil {
		return err
	}
	reg, err := registry.FromEnv()
	if err != nil {
		return err
	}
	res, err := verifysink.Verify(ctx, spec, pool, &verifysink.Env{Writers: codec.NewWriters(reg), Dir: dir}, opts, c.out)
	if err != nil {
		return err
	}
	if !res.OK() {
		return errQuiet
	}
	return nil
}
