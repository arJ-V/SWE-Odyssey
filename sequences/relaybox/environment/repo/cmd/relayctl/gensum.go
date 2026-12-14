package main

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// genSum is api/gen.sum for the tree as it is: the sha256 of every source and of everything
// generated from it. The gate (H2-gen-stale, H4-breaker-gen) checks the tree against it.
func genSum(root string) (string, error) {
	var b strings.Builder
	b.WriteString("# Written by `relayctl gen`: the sha256 of each source and of what was generated from it.\n")
	b.WriteString("# `relayctl verify` (H2-gen-stale, H4-breaker-gen) checks the tree against it.\n")
	for _, step := range [][2]string{{"source", "api/relay/v1/*.proto"}, {"gen", "gen/relay/v1/*.go"},
		{"source", "internal/breaker/machine.yaml"}, {"gen", "internal/breaker/table_gen.go"}} {
		paths, err := filepath.Glob(filepath.Join(root, step[1]))
		if err != nil {
			return "", err
		}
		sort.Strings(paths)
		for _, p := range paths {
			raw, err := os.ReadFile(p)
			if err != nil {
				return "", err
			}
			rel, _ := filepath.Rel(root, p)
			fmt.Fprintf(&b, "%s %s %s\n", step[0], filepath.ToSlash(rel), sha256Hex(raw))
		}
	}
	return b.String(), nil
}
