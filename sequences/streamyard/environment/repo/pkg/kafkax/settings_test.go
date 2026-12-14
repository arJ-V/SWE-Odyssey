package kafkax_test

import (
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// Every SY_ setting the repository's code reads is listed, with who sets it, in
// deploy/env/streamyard.env: a new setting is documented where operators look for it.
func TestEverySettingTheCodeReadsIsDocumented(t *testing.T) {
	const root = "../.."
	env, err := os.ReadFile(filepath.Join(root, "deploy", "env", "streamyard.env"))
	if err != nil {
		t.Fatal(err)
	}
	read := regexp.MustCompile(`(?:Getenv|LookupEnv|Lookup)\("(SY_[A-Z0-9_]+)"\)`)
	used := map[string]string{}
	err = filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() && (d.Name() == "gen" || d.Name() == "build" || d.Name() == "testdata") {
			return filepath.SkipDir
		}
		if d.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
			return nil
		}
		src, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		for _, m := range read.FindAllStringSubmatch(string(src), -1) {
			used[m[1]] = path
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(used) == 0 {
		t.Fatal("found no setting read by the code")
	}
	var missing []string
	for name, where := range used {
		if !regexp.MustCompile(`(?m)^#\s+` + name + `\s`).Match(env) {
			missing = append(missing, name+" (read in "+where+")")
		}
	}
	sort.Strings(missing)
	if len(missing) > 0 {
		t.Errorf("deploy/env/streamyard.env does not list:\n  %s", strings.Join(missing, "\n  "))
	}
}
