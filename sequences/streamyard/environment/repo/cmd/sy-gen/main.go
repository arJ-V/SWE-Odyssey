// sy-gen is `streamctl gen` on its own: it depends only on the generator, so it builds even when
// the rest of the tree does not compile against stale generated code (bin/streamctl runs it for
// `streamctl gen`).
package main

import (
	"fmt"
	"os"

	"streamyard/internal/codegen"
	"streamyard/pkg/registry"
)

func main() {
	root := "."
	if len(os.Args) > 1 {
		root = os.Args[1]
	}
	res, err := codegen.Run(root)
	if err == nil {
		var lock []registry.LockEntry
		if lock, err = registry.ComputeLock(root); err == nil {
			err = registry.WriteLock(root, lock)
		}
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "gen:", err)
		os.Exit(1)
	}
	fmt.Printf("gen: %d package(s) in %s, %s written\n", len(res.Outputs), codegen.OutDir, registry.LockPath)
}
