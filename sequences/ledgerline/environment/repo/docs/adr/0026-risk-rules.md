# ADR-0026: Risk rules over the feed

Status: accepted (2025-12)

## Context

Risk read `risk_signals` by hand to find cards used too often (ADR-0016). The rules lived in a
notebook that nobody checked against what the feed stores.

## Decision

- Rules, score components and teams are a contract, `contracts/risk_rules.yaml`, evaluated hourly
  and scored daily by `ll-risk-rules`.
- The contract names what the feed keys its windows on. The function checks it against the event's
  current schema and the feed's own `signal_key()` and evaluates nothing while they disagree
  (`signals_contract_broken`, an alarm).
- Alerts are decided by risk only. A score is an input for risk's review, never a decision.
- No answer, alert or view shows a card in full.

## Consequences

A change to what the feed counts by is a change to the contract in the same release, and
`risk_rules` is deployed with it.
