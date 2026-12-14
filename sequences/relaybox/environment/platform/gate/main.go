// Command relay-gate checks a relaybox tree against the house rules (`relayctl verify` runs it).
//
//	relay-gate --repo DIR    check the tree; one line per finding: FAIL <rule>  <where>: <what>
//	relay-gate rules         the rules, each with the house mechanism (ADR) it enforces
//
// Exit status: 0 no finding, 1 findings, 2 the tree could not be read. Exemptions are read from the
// tree's tools/gate/allowlist.yaml.
package main

import (
	"flag"
	"fmt"
	"os"

	"relaygate/gate"
)

func main() {
	if len(os.Args) > 1 && os.Args[1] == "rules" {
		for _, line := range gate.Rules() {
			fmt.Println(line)
		}
		return
	}
	fs := flag.NewFlagSet("relay-gate", flag.ContinueOnError)
	repo := fs.String("repo", ".", "the tree to check")
	fs.Usage = func() {
		fmt.Fprintln(os.Stderr, "usage: relay-gate [--repo DIR] | relay-gate rules")
		fmt.Fprintln(os.Stderr, "rules:")
		for _, line := range gate.Rules() {
			fmt.Fprintln(os.Stderr, "  "+line)
		}
	}
	if err := fs.Parse(os.Args[1:]); err != nil || fs.NArg() > 0 {
		fs.Usage()
		os.Exit(2)
	}
	os.Exit(gate.Run(*repo, os.Stdout, os.Stderr))
}
