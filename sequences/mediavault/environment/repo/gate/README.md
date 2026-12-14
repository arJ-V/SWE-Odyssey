# The verify gate

`bin/mvctl verify` checks the repository against the house rules: H1 to H7, each stated in an ADR
under `docs/adr/` (the ADR's "Enforcement" section says what the rule looks for). The gate itself
is a compiled tool installed on every workstation and in CI (`/opt/mediavault-tools/bin/mv-gate`;
`MV_GATE` points elsewhere); `mv-gate rules` lists the rules. It reads the repository only, so it
gives the same answer on a laptop, in review and in CI.

`config.yaml` here is the gate's only input besides the repository: which directories and files
each rule looks at. Changing what a rule enforces is a change to the gate, not to this repository.
