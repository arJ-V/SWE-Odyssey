package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"time"

	"gopkg.in/yaml.v3"

	"relaybox.invalid/relay/pkg/clock"
)

// service is one entry of deploy/services.yaml.
type service struct {
	Name     string            `yaml:"name"`     // the binary, build/<name>
	Instance string            `yaml:"instance"` // replicas are <instance>-1, <instance>-2, ...
	Replicas int               `yaml:"replicas"`
	Env      map[string]string `yaml:"env"`
	Args     []string          `yaml:"args"`
	DevOnly  bool              `yaml:"dev_only"`
}

func loadServices(repo string) ([]service, error) {
	raw, err := os.ReadFile(filepath.Join(repo, "deploy", "services.yaml"))
	if err != nil {
		return nil, err
	}
	var file struct {
		Services []service `yaml:"services"`
	}
	if err := yaml.Unmarshal(raw, &file); err != nil {
		return nil, fmt.Errorf("deploy/services.yaml: %w", err)
	}
	return file.Services, nil
}

func runDirs(repo string) (string, string) {
	return filepath.Join(repo, "build", "run"), filepath.Join(repo, "build", "logs")
}

func pidAlive(pid int) bool {
	return pid > 0 && syscall.Kill(pid, 0) == nil
}

func readPID(path string) int {
	raw, err := os.ReadFile(path)
	if err != nil {
		return 0
	}
	pid, _ := strconv.Atoi(strings.TrimSpace(string(raw)))
	return pid
}

func cmdUp(ctx context.Context, args []string) error {
	fs := flag.NewFlagSet("up", flag.ContinueOnError)
	noDev := fs.Bool("no-dev", false, "leave out dev_only processes (the development receiver)")
	foreground := fs.Bool("foreground", false, "run in one process group until interrupted")
	noBuild := fs.Bool("no-build", false, "start the binaries already in build/")
	if err := fs.Parse(args); err != nil || fs.NArg() > 0 {
		return errUsage
	}
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	loadEnv(repo)
	if !*noBuild {
		if err := deployBuild(ctx, &target{repo: repo}); err != nil {
			return err
		}
	}
	services, err := loadServices(repo)
	if err != nil {
		return err
	}
	runDir, logDir := runDirs(repo)
	for _, d := range []string{runDir, logDir} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			return err
		}
	}
	var started []*exec.Cmd
	for _, svc := range services {
		if svc.DevOnly && *noDev {
			continue
		}
		for i := 1; i <= svc.Replicas; i++ {
			instance := fmt.Sprintf("%s-%d", svc.Instance, i)
			pidFile := filepath.Join(runDir, instance+".pid")
			if pid := readPID(pidFile); pidAlive(pid) {
				return fmt.Errorf("%s is already running (pid %d); relayctl down first", instance, pid)
			}
			logFile, err := os.OpenFile(filepath.Join(logDir, instance+".log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
			if err != nil {
				return err
			}
			cmd := exec.Command(filepath.Join(repo, "build", svc.Name), svc.Args...)
			cmd.Dir, cmd.Stdout, cmd.Stderr = repo, logFile, logFile
			cmd.Env = append(os.Environ(), "RELAY_INSTANCE="+instance, "RELAY_RUN_DIR="+runDir)
			for _, k := range sortedKeys(svc.Env) {
				cmd.Env = append(cmd.Env, k+"="+svc.Env[k])
			}
			if !*foreground {
				cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
			}
			if err := cmd.Start(); err != nil {
				return fmt.Errorf("start %s: %w", instance, err)
			}
			logFile.Close()
			_ = os.WriteFile(pidFile, []byte(strconv.Itoa(cmd.Process.Pid)+"\n"), 0o644)
			fmt.Printf("started %-16s pid %-7d log build/logs/%s.log\n", instance, cmd.Process.Pid, instance)
			started = append(started, cmd)
		}
	}
	if !*foreground {
		return nil
	}
	fmt.Println("running in the foreground; interrupt to stop")
	<-ctx.Done()
	for _, cmd := range started {
		_ = cmd.Process.Signal(syscall.SIGTERM)
	}
	for _, cmd := range started {
		_ = cmd.Wait()
	}
	return nil
}

func cmdDown(ctx context.Context, args []string) error {
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	runDir, _ := runDirs(repo)
	pidFiles, _ := filepath.Glob(filepath.Join(runDir, "*.pid"))
	var alive []int
	for _, f := range pidFiles {
		if pid := readPID(f); pidAlive(pid) {
			_ = syscall.Kill(pid, syscall.SIGTERM)
			alive = append(alive, pid)
		}
	}
	deadline := clock.Real().Add(5 * time.Second)
	for _, pid := range alive {
		for pidAlive(pid) && clock.Real().Before(deadline) {
			clock.Sleep(ctx, 100*time.Millisecond)
		}
		if pidAlive(pid) {
			_ = syscall.Kill(pid, syscall.SIGKILL)
		}
	}
	files, _ := filepath.Glob(filepath.Join(runDir, "*"))
	for _, f := range files {
		os.Remove(f)
	}
	fmt.Printf("stopped %d process(es)\n", len(alive))
	return nil
}

func cmdStatus(ctx context.Context, args []string) error {
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	loadEnv(repo)
	runDir, _ := runDirs(repo)
	pidFiles, _ := filepath.Glob(filepath.Join(runDir, "*.pid"))
	sort.Strings(pidFiles)
	if len(pidFiles) == 0 {
		fmt.Println("no processes (relayctl up starts them)")
	}
	for _, f := range pidFiles {
		instance := strings.TrimSuffix(filepath.Base(f), ".pid")
		pid := readPID(f)
		state := "running"
		if !pidAlive(pid) {
			state = "stopped"
		}
		loops := ""
		if raw, err := os.ReadFile(filepath.Join(runDir, instance+".status.json")); err == nil {
			var st struct {
				ClaimMode string `json:"claim_mode"`
				Loops     []struct {
					Name    string `json:"name"`
					Mode    string `json:"mode"`
					Running bool   `json:"running"`
				} `json:"loops"`
			}
			if json.Unmarshal(raw, &st) == nil {
				var parts []string
				for _, l := range st.Loops {
					p := l.Name + " (" + l.Mode
					if l.Mode == "singleton" {
						if l.Running {
							p += ", held here"
						} else {
							p += ", not held"
						}
					}
					parts = append(parts, p+")")
				}
				loops = "claim mode " + st.ClaimMode + "; loops: " + strings.Join(parts, ", ")
			}
		}
		fmt.Printf("%-16s pid %-7d %-8s %s\n", instance, pid, state, loops)
	}
	pool, err := openDB(ctx)
	if err != nil {
		return nil // the processes are listed; the database may be down
	}
	defer pool.Close()
	rows, err := pool.Query(ctx, `SELECT name, COALESCE(holder, '-'),
			COALESCE(to_char(lease_until AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'), lease_until::text, '-')
		FROM singletons ORDER BY name`)
	if err != nil {
		return err
	}
	defer rows.Close()
	fmt.Println("singletons:")
	n := 0
	for rows.Next() {
		var name, holder, expires string
		if err := rows.Scan(&name, &holder, &expires); err != nil {
			return err
		}
		fmt.Printf("  %-20s holder %-16s lease until %s\n", name, holder, expires)
		n++
	}
	if n == 0 {
		fmt.Println("  (no rows)")
	}
	return rows.Err()
}
