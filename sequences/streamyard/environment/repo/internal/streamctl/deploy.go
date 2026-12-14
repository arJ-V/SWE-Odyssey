package streamctl

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"streamyard/internal/codegen"
	"streamyard/internal/deploy"
	"streamyard/internal/sandbox"
	"streamyard/pkg/registry"
)

func init() {
	register("deploy", "deploy the repository (--all | --component NAME..., --rehearse REF)", runDeploy)
	register("verify", "run the house gate (sy-gate) over the repository", runVerify)
	register("gen", "generate gen/avro and schemas/registry.lock from schemas/", runGen)
	register("check-schemas", "compare schemas/ with the registry (--reader: our readers against every writer)", runCheckSchemas)
	register("db", "db sum: write db/migrations.sum", runDB)
}

type multi []string

func (m *multi) String() string     { return strings.Join(*m, ",") }
func (m *multi) Set(v string) error { *m = append(*m, v); return nil }

func runDeploy(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("deploy")
	all := fs.Bool("all", false, "every component, in order")
	var comps multi
	fs.Var(&comps, "component", "a component (repeatable)")
	rehearse := fs.String("rehearse", "", "rehearse the release on a sandbox: deploy REF there, then this tree")
	if _, err := parse(fs, args); err != nil {
		return err
	}
	if *all {
		comps = deploy.Components
	}
	if *rehearse != "" {
		return rehearseRelease(ctx, c, *rehearse)
	}
	if len(comps) == 0 {
		return usage("give --all or --component NAME (components: %s)", strings.Join(deploy.Components, ", "))
	}
	env, err := deploy.Open(ctx, c.repo(), c.out)
	if err != nil {
		return err
	}
	defer env.Close()
	return env.Run(ctx, comps)
}

// rehearseRelease deploys REF to a new sandbox, then this tree on top of it (ADR 0006).
func rehearseRelease(ctx context.Context, c *cli, ref string) error {
	root := c.repo()
	prev, err := os.MkdirTemp("", "streamctl-rehearse-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(prev)
	archive := exec.CommandContext(ctx, "sh", "-c", fmt.Sprintf("git -C %q archive %q | tar -x -C %q", root, ref, prev))
	archive.Stderr = c.err
	if err := archive.Run(); err != nil {
		return fmt.Errorf("rehearse: reading %s: %w", ref, err)
	}
	sb, err := sandbox.Create(ctx, root, c.out)
	if err != nil {
		return err
	}
	c.printf("rehearse: sandbox %s; deploying %s there\n", sb.Name, ref)
	sb.Apply()
	for _, tree := range []string{prev, root} {
		env, err := deploy.Open(ctx, tree, c.out)
		if err != nil {
			return err
		}
		err = env.Run(ctx, deploy.Components)
		env.Close()
		if err != nil {
			return fmt.Errorf("rehearse (%s): %w", filepath.Base(tree), err)
		}
	}
	c.printf("rehearse: ok. The sandbox stays for inspection: %s; drop it with streamctl sandbox drop %d\n", sb.Env(), sb.Number)
	return nil
}

// gatePath finds the house gate.
func gatePath() string {
	if g := os.Getenv("SY_GATE"); g != "" {
		return g
	}
	if p, err := exec.LookPath("sy-gate"); err == nil {
		return p
	}
	return "/opt/sy-tools/bin/sy-gate"
}

func runVerify(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("verify")
	if _, err := parse(fs, args); err != nil {
		return err
	}
	gate := exec.CommandContext(ctx, gatePath(), "check", "--repo", c.repo())
	gate.Stdout, gate.Stderr = c.out, c.err
	return gate.Run()
}

func runGen(ctx context.Context, c *cli, args []string) error {
	if _, err := parse(c.flags("gen"), args); err != nil {
		return err
	}
	root := c.repo()
	res, err := codegen.Run(root)
	if err != nil {
		return err
	}
	lock, err := registry.ComputeLock(root)
	if err != nil {
		return err
	}
	if err := registry.WriteLock(root, lock); err != nil {
		return err
	}
	c.printf("gen: %d package(s) in %s, %s written\n", len(res.Outputs), codegen.OutDir, registry.LockPath)
	return nil
}

func runCheckSchemas(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("check-schemas")
	reader := fs.Bool("reader", false, "check our reader schemas against every registered writer version")
	if _, err := parse(fs, args); err != nil {
		return err
	}
	reg, err := registry.FromEnv()
	if err != nil {
		return err
	}
	if *reader {
		return registry.CheckReaders(ctx, reg, c.repo(), c.out)
	}
	return registry.CheckSchemas(ctx, reg, c.repo(), false, c.out)
}

func runDB(ctx context.Context, c *cli, args []string) error {
	pos, err := parse(c.flags("db"), args)
	if err != nil {
		return err
	}
	if len(pos) != 1 || pos[0] != "sum" {
		return usage("usage: streamctl db sum")
	}
	if err := deploy.WriteSum(c.repo()); err != nil {
		return err
	}
	c.printf("db: %s written\n", deploy.SumPath)
	return nil
}
