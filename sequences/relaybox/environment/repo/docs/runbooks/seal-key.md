# Runbook: the sealing key

`RELAY_SEAL_KEY` encrypts sealed values: endpoint signing secrets, audit sink tokens, stored responses
that hold a secret (ADR 0008). It lives in the secret store and in processes' environment, nowhere else.

## A process says "RELAY_SEAL_KEY must be 64 hex digits"

The process started without the key, or with a malformed one. Workers cannot sign, the exporter cannot
open sink tokens, and creating an endpoint fails. Fix the process's environment from the secret store
and restart it. Never generate a new key to make the error go away: every sealed value would stop
opening.

## "message authentication failed" opening a sealed value

The value was sealed under another key, or for another row (sealed values are bound to their table,
tenant and row), or it was edited. Check:

1. every process has the same key version (the secret store's history);
2. nobody copied a sealed column from one row to another (a hand-written repair is the usual cause);
3. the database was not restored from a backup made under an older key without that key
   (docs/operations/backups.md).

## Suspected key exposure

This is a security incident: page the security on-call. The key protects secrets whose own exposure
would let a party forge requests to customers (signing secrets) and to their SIEMs (sink tokens). The
response is decided with security; the technical steps (a new key, re-sealing every value under it,
replacing exposed secrets with the customers) are planned with them, not improvised.
