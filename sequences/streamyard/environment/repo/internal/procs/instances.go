package procs

// What `streamctl up` leaves behind for each process it starts, read back as data: a pid file
// var/run/<service>.<n>.pid and a log var/log/<service>.<n>.log under the repository, and in a
// sandbox shell (SY_NAMESPACE set) var/run/<namespace>/ and var/log/<namespace>/, so the deployed
// environment's processes and each sandbox's are started, listed and stopped apart (ADR 0006).
// streamctl's up, down and status write and act on them; Instances and Binaries are for tools
// that only report (streamctl doctor).

import (
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"time"

	"streamyard/pkg/topics"
)

// RunDir is where the pid files of this shell's environment are.
func RunDir(root string) string { return filepath.Join(root, "var", "run", topics.Namespace()) }

// LogDir is where the logs of this shell's environment are.
func LogDir(root string) string { return filepath.Join(root, "var", "log", topics.Namespace()) }

// Instance is one replica of a service.
type Instance struct {
	Service string
	Index   int
	PID     int       // 0 when there is no pid file
	Alive   bool      // the pid is a live process
	Since   time.Time // when the pid file was written: when up started it
	Log     string    // the log's path
	LogSize int64     // -1 when there is no log
}

// Name is the instance's name, as in its files: sy-orders.1.
func (i Instance) Name() string { return fmt.Sprintf("%s.%d", i.Service, i.Index) }

// State is how status words it: running, stopped, or exited (a pid file whose process is gone).
func (i Instance) State() string {
	switch {
	case i.Alive:
		return "running"
	case i.PID > 0:
		return "exited"
	}
	return "stopped"
}

func readInstance(root, service string, index int) Instance {
	inst := Instance{Service: service, Index: index, LogSize: -1}
	inst.Log = filepath.Join(LogDir(root), inst.Name()+".log")
	if st, err := os.Stat(inst.Log); err == nil {
		inst.LogSize = st.Size()
	}
	pidFile := filepath.Join(RunDir(root), inst.Name()+".pid")
	data, err := os.ReadFile(pidFile)
	if err != nil {
		return inst
	}
	pid, err := strconv.Atoi(strings.TrimSpace(string(data)))
	if err != nil || pid <= 0 {
		return inst
	}
	inst.PID = pid
	inst.Alive = syscall.Kill(pid, 0) == nil
	if st, err := os.Stat(pidFile); err == nil {
		inst.Since = st.ModTime()
	}
	return inst
}

// Instances returns every replica of every service of deploy/services.yaml, in the file's order.
func Instances(root string, svcs *topics.Services) []Instance {
	var out []Instance
	for _, s := range svcs.Services {
		for i := 1; i <= max(s.Replicas, 1); i++ {
			out = append(out, readInstance(root, s.Name, i))
		}
	}
	return out
}

// Strays returns the instances with a pid file that deploy/services.yaml does not account for: a
// service since removed from it, or a replica above its count. `streamctl down` stops them too;
// `up` and `status` do not see them.
func Strays(root string, svcs *topics.Services) []Instance {
	known := map[string]bool{}
	for _, inst := range Instances(root, svcs) {
		known[inst.Name()] = true
	}
	entries, err := os.ReadDir(RunDir(root))
	if err != nil {
		return nil
	}
	var out []Instance
	for _, e := range entries {
		name, ok := strings.CutSuffix(e.Name(), ".pid")
		if !ok || known[name] {
			continue
		}
		dot := strings.LastIndex(name, ".")
		if dot < 0 {
			continue
		}
		n, err := strconv.Atoi(name[dot+1:])
		if err != nil {
			continue
		}
		out = append(out, readInstance(root, name[:dot], n))
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name() < out[j].Name() })
	return out
}

// Binary is a service's binary in build/, as `streamctl deploy --component build` leaves it.
type Binary struct {
	Service string
	Path    string
	Built   time.Time // zero when missing
	Stale   bool      // a source is newer than the binary
}

// Binaries checks build/<cmd> of every service against the newest source of the module: Go
// files, go.mod and YAML under cmd/, internal/, pkg/ and gen/ (the rule bin/streamctl applies to
// itself). It returns the newest source too.
func Binaries(root string, svcs *topics.Services) ([]Binary, string, error) {
	newest, at, err := NewestSource(root)
	if err != nil {
		return nil, "", err
	}
	var out []Binary
	for _, s := range svcs.Services {
		b := Binary{Service: s.Name, Path: filepath.Join(root, "build", s.Cmd)}
		if st, err := os.Stat(b.Path); err == nil {
			b.Built = st.ModTime()
			b.Stale = at.After(b.Built)
		}
		out = append(out, b)
	}
	return out, newest, nil
}

// NewestSource returns the most recently modified source file of the module (relative to root)
// and its time.
func NewestSource(root string) (string, time.Time, error) {
	var newest string
	var at time.Time
	consider := func(path string, info fs.FileInfo) {
		if info.ModTime().After(at) {
			newest, at = path, info.ModTime()
		}
	}
	if st, err := os.Stat(filepath.Join(root, "go.mod")); err == nil {
		consider("go.mod", st)
	}
	for _, dir := range []string{"cmd", "internal", "pkg", "gen"} {
		err := filepath.WalkDir(filepath.Join(root, dir), func(path string, d fs.DirEntry, err error) error {
			if err != nil {
				if os.IsNotExist(err) {
					return filepath.SkipDir
				}
				return err
			}
			if d.IsDir() {
				return nil
			}
			name := d.Name()
			if !strings.HasSuffix(name, ".go") && !strings.HasSuffix(name, ".yaml") {
				return nil
			}
			info, err := d.Info()
			if err != nil {
				return nil
			}
			rel, _ := filepath.Rel(root, path)
			consider(rel, info)
			return nil
		})
		if err != nil {
			return "", time.Time{}, err
		}
	}
	return newest, at, nil
}
