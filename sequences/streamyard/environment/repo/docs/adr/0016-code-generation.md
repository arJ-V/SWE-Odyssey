# ADR 0016: Code generation

Status: accepted (2025-08).

## Decision

`streamctl gen` generates one Go package per contract under `gen/avro/` from `schemas/`
(`internal/codegen`): the reader schema text (`Schema`), the subject and version, and one type per
named Avro type (records as structs with `avro` tags, enums as string types with a constant per
symbol, nullable unions as pointers, timestamps as `time.Time`). `schemas/gen.yaml` maps subjects to
packages. The latest version of an owned subject is the reader; for another team's topic the
reader schema in `schemas/consumers/` is. `gen/avro/gen.sum` records the sha256 of every input
and output, and `streamctl gen` writes `schemas/registry.lock` too. Generated code is committed
and never edited by hand (gate `H1-gen-stale`).
