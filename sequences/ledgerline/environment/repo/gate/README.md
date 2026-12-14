# The verify gate

`bin/ledgerctl verify` checks the repository against the house rules before a change ships. It
runs two things and fails if either finds something:

1. **`ledger-gate`**, the platform team's gate (installed on every workstation and CI runner at
   `/opt/ledgerline-tools/bin/ledger-gate`; `LEDGER_GATE` points elsewhere). It reads the
   repository only and needs no AWS access. Its settings are `gate/config.yaml`: the code roots it
   reads, the registered ledger writers and their exemptions, the money module and the names of
   amounts, the event publisher and catalog. `ledger-gate rules` lists the rules; each one is a
   decision in `docs/adr/` (the ADR says what the rule is and why).
2. **The contract checks** in `contracts/checks/`, one module per check, owned by this team:
   checks of our registries that only this repository's code can make.

A finding is printed as `FAIL <rule>  <where>: <what>`: the rule that was broken and the file,
line or registry entry that broke it.

Changing `gate/config.yaml` is a design decision (registering a ledger writer, adding an
exemption), reviewed as such.
