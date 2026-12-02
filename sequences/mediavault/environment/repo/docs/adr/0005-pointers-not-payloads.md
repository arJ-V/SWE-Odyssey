# ADR 0005: the rendition machine carries pointers, not payloads

Status: accepted

## Context

Step Functions limits the size of what flows through a machine: an execution's input, and the
input and output of every state, may not exceed 256 KB. Our assets do not fit that budget.
Originals are megabytes, and even the descriptive data around an asset has no upper bound.

## Decision

What travels through `RenditionMachine` is small and fixed in size: the tenant id, the asset
id, object keys, the names of the kinds to render, and one status per kind coming back.
Everything else is read where it is needed: a task looks the asset up in the catalog and the
profile up by kind.

- A task's result is either dropped (`ResultPath: null`) or reduced to `kind` and `status`.
- The render function returns `{"kind": ..., "status": ...}` and nothing else.
- `common/sfn.py` is the one place that starts executions. It measures the input and refuses
  to start one that is over the limit, so the failure is the same in every environment.

## Enforcement

`mvctl verify`, rule `H5-pointers`: a Task in `statemachines/` that keeps more of its result
than `kind` and `status`, and a Pass state inside a Map that produces more than those.
