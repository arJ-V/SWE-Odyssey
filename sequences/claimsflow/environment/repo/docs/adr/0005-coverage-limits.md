# ADR 0005: Limits live on the policy and are enforced where the money moves

Status: accepted

## Context

A policy covers one line of business up to limits: at least an annual limit, and for some lines
more. Limits were once checked when a claim was approved; two claims approved in the same minute
then both passed the check.

## Decision

- `model/lines.yaml` names, per line of business, the limits its policies hold, the fields a
  claim on that line must carry, and the checks `cf-validate` runs.
- A policy row holds `limits` (a map with every limit its line names) and what it has been paid
  per calendar year (`paid_<year>`).
- The paid total is checked against the limit, and raised, in the same DynamoDB transaction that
  writes the payout row. Nothing earlier in the workflow decides whether a payout fits.
- A payout that does not fit the annual limit is not made; the claim is `denied` with reason
  `limit_exceeded`.

## Consequences

- A new line of business is: an entry in `model/lines.yaml`, rows in `rules/routing.csv`, and a
  policy plan for the seed (`services/seed/policy_plans.json`) that gives its policies every limit
  the line names. `claimctl verify` (`H5-line-limits`) checks the three against each other.
