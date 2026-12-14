# 2026-01-29: A deploy stopped by a package over the size limit

**Duration:** 11:20 to 12:05 UTC. **Impact:** a release was half deployed for 45 minutes. The
components after `finance_reports` kept their previous code, and the release's release step did not
run until the deploy was repeated.

## What happened

- An engineer had made a virtual environment inside `services/finance_reports/` to try a
  spreadsheet library for a report.
- 11:20 `deploy.py --all` packaged the function's directory, environment included: 61 MB compressed.
  Lambda refused the code (`RequestEntityTooLargeException`) and the deploy stopped at the
  component.
- Components before it had their new code; `webhooks`, `risk_rules`, `api_release` and `ops` did not.
- 11:50 The environment was found and removed; 12:05 the deploy was run again, whole.

## Why

Packaging took every file under the directory. Nothing said what belongs in a function package, and
the limit was found by Lambda, not by us.

## What changed

- Packages leave out dotfiles and dot-directories, `__pycache__` and `.pyc` files (`_packaged()` in
  `deploy/support.py`).
- The README states it: a function has boto3 and the standard library, nothing else. A library a
  function needs is a design decision, not a local install.
- A failed deploy is repeated whole (`deploy.py --all`); components are idempotent, and the `ops`
  component applies what is missing (ADR-0013). Nobody deploys "the rest" component by component
  from memory.

## What we keep

A deploy that stops halfway leaves the account between two releases. It is finished before anything
else is deployed.
