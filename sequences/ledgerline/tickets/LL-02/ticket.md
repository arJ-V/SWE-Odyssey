# Captures and refunds posted twice after late retries

Two merchants report double charges and one a double refund. Their clients had retried requests
they believed had timed out, sometimes within the second, sometimes many minutes later, always
with the same `client_ref`. Last week's poster outage also left requests on the dead-letter
queue; some of them went through before the outage hit them, and nobody knows which.

A repeated request, with the same `merchant_id` and `client_ref`, must have no further effect
however late it arrives and whether or not the first attempt has finished, and must get the same
response body as the first. Two merchants using the same `client_ref` are making two requests,
as today. `python3 tools/replay_dlq.py` must be safe to run, and to run again. The requests
waiting on the dead-letter queue are dealt with as part of this release: those that went through
post nothing, the others are posted once, and the queue is empty afterwards. The posting request
format stays as it is.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.
