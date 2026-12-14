# Runbook: retiring an ingest path

Last reviewed: 2025-02.

When an ingest path (an API version, a queue, a bridge) has no callers left:

1. **Find the callers.** Check the access logs and the keys that still use the path; move each
   caller to the current API first.
2. **Stop the path.** Remove its process from `deploy/services.yaml` and stop it everywhere it
   runs; remove its code and its build target.
3. **Drain what is in flight.** Wait until its stream has no messages left
   (`relayctl nats streams` shows the message count).
4. **Remove the stream.** Delete it with `relayctl nats rm-stream <NAME>`, then remove it from
   `deploy/nats/streams.yaml` so deploys do not create it again.
5. **Clean up.** Remove the scopes only the path used from the keys that have them, and update
   `docs/architecture.md`.

Announce the retirement in the platform channel a week ahead.
