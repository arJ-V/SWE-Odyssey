// Command featread-vectors answers the gate's H3-vectors request (JSON on stdin) with featread's
// encoder and codec (package vectors). `bin/featctl validate` runs it; to run it by hand:
//
//	bin/featctl validate --rule H3-vectors
package main

import (
	"fmt"
	"os"

	"featurely/clients/go/featread/vectors"
)

func main() {
	if err := vectors.Run(os.Stdin, os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, "featread-vectors:", err)
		os.Exit(1)
	}
}
