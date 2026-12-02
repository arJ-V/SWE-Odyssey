# ADR-0008: Registries are YAML that every runtime reads the same way

Status: accepted

## Context

The registries in `contracts/` are read by Lambda functions, by tools on a workstation and by
the verify gate. The Lambda runtime has no YAML library and we do not vendor one.

## Decision

- Registries are written in a small subset of YAML and read at run time with
  `common/yamlish.py` (through `common/registry.py`). The module's docstring lists what the
  subset contains.
- `contracts/` is packaged into every function beside `common/`, so a function always reads the
  registry it was deployed with. A registry change reaches a function when the function is
  deployed again.

## Consequences

`ledgerctl verify` (rule `R1-registry-format`) reads every YAML file under `contracts/` with a
full parser and with `common/yamlish.py` and fails when the two disagree.
