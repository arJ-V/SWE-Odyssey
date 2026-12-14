package streamctl

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"streamyard/internal/procs"
	"streamyard/pkg/pg"
	"streamyard/pkg/topics"
)

func init() {
	register("up", "start the services of deploy/services.yaml from build/ (skips paused ones)", runUp)
	register("down", "stop the services started by up", runDown)
	register("status", "the services: running, stopped or paused", runStatus)
}

// up, down and status act on the processes of this shell's environment: the deployed one, or the
// sandbox SY_NAMESPACE names (procs.RunDir).
func runDir(root string) string { return procs.RunDir(root) }
func logDir(root string) string { return procs.LogDir(root) }

type instance struct {
	service string
	index   int
}

func (i instance) name() string { return fmt.Sprintf("%s.%d", i.service, i.index) }

func pidOf(root string, i instance) (int, bool) {
	data, err := os.ReadFile(filepath.Join(runDir(root), i.name()+".pid"))
	if err != nil {
		return 0, false
	}
	pid, err := strconv.Atoi(strings.TrimSpace(string(data)))
	if err != nil {
		return 0, false
	}
	if syscall.Kill(pid, 0) != nil {
		return pid, false
	}
	return pid, true
}

// paused reads service_state.
func paused(ctx context.Context) (map[string]string, error) {
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return nil, err
	}
	defer pool.Close()
	rows, err := pool.Query(ctx, `SELECT service, changed_by FROM service_state WHERE paused`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := map[string]string{}
	for rows.Next() {
		var s, by string
		if err := rows.Scan(&s, &by); err != nil {
			return nil, err
		}
		out[s] = by
	}
	return out, rows.Err()
}

func runUp(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("up")
	only := fs.String("only", "", "start only these services (comma-separated)")
	if _, err := parse(fs, args); err != nil {
		return err
	}
	root := c.repo()
	svcs, err := topics.LoadServices(root)
	if err != nil {
		return err
	}
	stopped, err := paused(ctx)
	if err != nil {
		return err
	}
	want := map[string]bool{}
	for _, s := range strings.Split(*only, ",") {
		if s = strings.TrimSpace(s); s != "" {
			want[s] = true
		}
	}
	for _, d := range []string{runDir(root), logDir(root)} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			return err
		}
	}
	for _, svc := range svcs.Services {
		if len(want) > 0 && !want[svc.Name] {
			continue
		}
		if by, ok := stopped[svc.Name]; ok {
			c.printf("up: %s is paused (%s); not started\n", svc.Name, by)
			continue
		}
		bin := filepath.Join(root, "build", svc.Cmd)
		if _, err := os.Stat(bin); err != nil {
			return fmt.Errorf("up: %s: no %s (streamctl deploy --component build)", svc.Name, bin)
		}
		for i := 1; i <= svc.Replicas; i++ {
			inst := instance{svc.Name, i}
			if pid, alive := pidOf(root, inst); alive {
				c.printf("up: %s already running (pid %d)\n", inst.name(), pid)
				continue
			}
			logf, err := os.OpenFile(filepath.Join(logDir(root), inst.name()+".log"), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
			if err != nil {
				return err
			}
			cmd := exec.Command(bin)
			cmd.Dir = root
			cmd.Stdout, cmd.Stderr = logf, logf
			cmd.Env = append(os.Environ(), "SY_REPO="+root, "SY_INSTANCE="+inst.name())
			for k, v := range svc.Env {
				cmd.Env = append(cmd.Env, k+"="+v)
			}
			cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
			if err := cmd.Start(); err != nil {
				logf.Close()
				return fmt.Errorf("up: %s: %w", inst.name(), err)
			}
			logf.Close()
			pid := cmd.Process.Pid
			_ = os.WriteFile(filepath.Join(runDir(root), inst.name()+".pid"), []byte(strconv.Itoa(pid)), 0o644)
			_ = cmd.Process.Release()
			rel, _ := filepath.Rel(root, filepath.Join(logDir(root), inst.name()+".log"))
			c.printf("up: %s started (pid %d), log %s\n", inst.name(), pid, rel)
		}
	}
	return nil
}

func runDown(ctx context.Context, c *cli, args []string) error {
	if _, err := parse(c.flags("down"), args); err != nil {
		return err
	}
	root := c.repo()
	entries, _ := os.ReadDir(runDir(root))
	for _, e := range entries {
		if !strings.HasSuffix(e.Name(), ".pid") {
			continue
		}
		name := strings.TrimSuffix(e.Name(), ".pid")
		svc, idx, _ := strings.Cut(name, ".")
		n, _ := strconv.Atoi(idx)
		inst := instance{svc, n}
		if pid, alive := pidOf(root, inst); alive {
			_ = syscall.Kill(pid, syscall.SIGTERM)
			for i := 0; i < 50; i++ {
				if syscall.Kill(pid, 0) != nil {
					break
				}
				time.Sleep(100 * time.Millisecond)
			}
			if syscall.Kill(pid, 0) == nil {
				_ = syscall.Kill(pid, syscall.SIGKILL)
			}
			c.printf("down: %s stopped\n", name)
		}
		_ = os.Remove(filepath.Join(runDir(root), e.Name()))
	}
	return nil
}

func runStatus(ctx context.Context, c *cli, args []string) error {
	if _, err := parse(c.flags("status"), args); err != nil {
		return err
	}
	root := c.repo()
	svcs, err := topics.LoadServices(root)
	if err != nil {
		return err
	}
	stopped, err := paused(ctx)
	if err != nil {
		return err
	}
	c.printf("%-20s %-18s %-8s %s\n", "SERVICE", "GROUP", "REPLICA", "STATE")
	for _, svc := range svcs.Services {
		for i := 1; i <= svc.Replicas; i++ {
			state := "stopped"
			if pid, alive := pidOf(root, instance{svc.Name, i}); alive {
				state = fmt.Sprintf("running (pid %d)", pid)
			}
			if by, ok := stopped[svc.Name]; ok {
				state += fmt.Sprintf(", paused by %s", by)
			}
			c.printf("%-20s %-18s %-8d %s\n", svc.Name, svc.Group, i, state)
		}
	}
	return nil
}
