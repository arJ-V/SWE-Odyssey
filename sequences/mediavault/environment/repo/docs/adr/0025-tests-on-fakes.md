# ADR 0025: unit tests run in process, against fakes of the AWS calls we make

Status: accepted

## Context

The pipeline's behaviour is mostly about AWS calls: a conditional write that must refuse, a batch
read that comes back with unprocessed keys, a transaction whose condition check fails, a query that
pages after five items. Tests that ran against a deployed environment were slow (minutes per run),
needed a deploy before every run, shared state with whatever else was in the environment, and could
not make a service misbehave on purpose. Mocking libraries that patch the AWS SDK were tried; they
accepted calls the real services refuse (an update expression naming an attribute twice, a
condition on a key the item does not have) and tests passed against them that failed on deploy.

## Decision

Unit tests (`tests/`) run with `python3 -m unittest discover tests`, in one process, with no network
and no deployed environment.

- **Fakes, not mocks.** Each family of tests has a module of fakes that implements the calls the code
  under test makes, with the services' semantics: `tests/console/fakes.py` (DynamoDB expressions and
  transactions, S3, KMS), `tests/portal/fakes.py` (projections, filters, pages of five items, batch
  reads that leave keys unprocessed), `tests/indexer/fakes.py` (batch calls with unprocessed items,
  transactions with condition checks, Lambda, S3 signing). A call or an expression a fake does not
  implement raises `Unsupported` instead of answering something plausible.
- **Installed where the code gets its clients.** Code reaches AWS through `common/aws.py`; tests
  put the fakes into its client cache (`aws._clients`) and clear it afterwards. No code under test
  knows it is being tested.
- **Functions loaded as Lambda loads them.** A function's modules import each other by plain names
  (`handler`, `routes`, ...), so each family's environment module (`tests/indexer/indexer_env.py`
  `load()`/`unload()`, `tests/portal/portal_env.py`, `tests/console/console_env.py`) puts the
  service directory on the path, imports fresh, and drops the modules from `sys.modules` afterwards,
  so two services' `handler` modules never meet.
- **The real neighbour where there is one.** A feature that calls another of our functions is tested
  against that function's real handler running on the same fakes: the edge and shares against
  `services/deliver`, exports against delivery and the real export tasks, `tools/audit_export.py`
  against exports made by `mv-export`'s code.
- **Statics are tests too.** Each feature's `test_component.py` compares what is declared with what
  the code does: the component's routes with the function's, the role with the calls made, the
  runbook with the routes, error codes and actions.

Tests that need the deployed system are the acceptance checks that run after a deployment, not unit
tests.

## Consequences

The suite runs in seconds and on any machine with Python and `boto3` (the workstation's Python, and
the 3.9 some laptops still have: modules start with `from __future__ import annotations`).
`tests/test_gate.py` is skipped where the gate binary is not installed.

A fake is code to maintain. When the code starts making a new call, the fake gains it in the same
change, with the service's documented behaviour, and a test that shows the refusal cases.

The fakes are only as right as their authors' reading of the service. When a deployed check finds a
difference, the fake is fixed first, then the code.

## Enforcement

Review, and `Unsupported`: a change that makes a call no fake knows fails its tests until the fake
learns it.
