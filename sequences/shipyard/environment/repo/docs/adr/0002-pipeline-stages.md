# ADR 0002: a deploy is a list of stages, and every stage can be undone

Status: accepted

## Context

The first deploy script was one long function. When step four failed, steps one to three stayed
done, and what "done" meant depended on who had last edited the script.

## Decision

- The stages of a deploy and their order are data: `pipeline/stages.yaml`.
- A stage is a module `pipeline/stages/<name>.py` with two functions:
  `run(ctx)` does the work and may return a dict of details for the release record;
  `rollback(ctx)` undoes what `run` did. A stage with nothing to undo still has a `rollback`,
  and says why in its docstring.
- The runner calls `run` for each listed stage in order. When one raises, it calls `rollback`
  on the stages that had completed, last first, and records the release as `failed` at the
  stage that raised. The failing stage itself is not rolled back by the runner: a stage cleans
  up after its own partial work before it raises.
- Stages talk to each other only through the context (`pipeline/context.py`).
- Anything that changes what is live (a version, the alias) happens inside a stage, so that it
  is ordered, recorded and undoable. Lambda calls go through `common/lambda_ops.py`.

## Consequences

`shipctl verify` (rule `H2-pipeline-stages`) fails when a listed stage has no module, when a
stage module lacks `run` or `rollback`, and when a module exists in `pipeline/stages/` that
`stages.yaml` does not list. Adding a step to a deploy is adding a module and a line.
