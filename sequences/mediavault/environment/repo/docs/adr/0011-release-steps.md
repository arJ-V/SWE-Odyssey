# ADR 0011: changes to stored data ship as release steps

Status: accepted

## Context

Most releases change code. Some also have to change what is already stored: records written by
an earlier version, objects in an old place, a setting that moves. Those changes used to be run by
hand from a laptop after the deploy. Some were run twice, one was run against the wrong
environment, and nobody could tell afterwards which environments had had which fix.

## Decision

A change to stored data is a release step: a module `deploy/releases/NNNN_<name>.py` with a
one-line docstring and a function `run() -> dict` that returns what it did. It ships in the same
change as the code that needs it.

- The deploy runs it: the `release` component (last in deploy order) runs every step the
  environment has not recorded, in number order, inside the function `mv-release`, and records it
  in the table `ops_applied` (`bin/mvctl ops list`). A step that fails is not recorded and the
  deploy fails; the next deploy runs it again, so a step must be safe to run again after a
  partial run.
- A step works on the environment as it finds it. It reads what is stored rather than assuming
  what an earlier release wrote, and it does not depend on the order in which records come back.
- Numbers are taken in order and never reused. Steps that every environment has run are removed
  from the repository; their numbers stay taken, and the deploy refuses a step whose number an
  environment has recorded under another name.
- Nothing changes stored customer data by hand: the workstation identity cannot write the
  catalog, and a change that only works because someone ran a command is not done.

## Enforcement

`mvctl verify`, rule `H7-release-steps`: a module in `deploy/releases/` (besides the runner) that is
not named `NNNN_<name>.py`, has no docstring or no `run()`, or shares its number with another.
Whether an environment already used a number is checked by the deploy itself.

## Consequences

A new environment runs the steps in the repository and nothing else, so a step must also do the
right thing, usually nothing, where there is nothing to change.
