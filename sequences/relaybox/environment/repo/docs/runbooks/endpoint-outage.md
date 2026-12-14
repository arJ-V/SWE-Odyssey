# Runbook: a customer endpoint is down

Decision: ADR 0004.

## What the system does

1. The endpoint fails (5xx, connection failures, timeouts). After 5 failures within 60 s its
   breaker opens.
2. While the breaker is open, the endpoint's deliveries that come due are **held**
   (`state = held`); retries already scheduled are held when they come due.
3. After the cooldown (30 s, doubling with every consecutive open, at most 10 min) the breaker goes
   half-open and one held delivery is sent as the **probe**.
4. If the probe succeeds, the breaker closes and the held deliveries are **released**. If it fails,
   the breaker opens again, for a longer cooldown.

Other tenants are not affected: held deliveries are not dispatched.

## Looking at it

```sh
relayctl breaker show                      # every breaker that is not closed
relayctl breaker show ep-...               # one endpoint: state, consecutive opens, next half-open, probe
relayctl deliveries list --endpoint ep-... --state held
relayctl deliveries show <delivery id>     # its attempts and their answers
```

`Admin.GetBreaker` gives the same to support tooling.

## What to do

- Usually nothing: the breaker recovers by itself once the endpoint answers.
- Tell the customer when an endpoint has been open for more than an hour.
- Do not change `endpoint_breakers` by hand, and do not publish held deliveries yourself (ADR 0004,
  ADR 0009).
