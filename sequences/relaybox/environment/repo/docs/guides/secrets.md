# Your endpoint's secret

Each endpoint has a signing secret, `whsec_...`. relaybox signs every request to the endpoint with it,
and your receiver verifies with it ([verifying.md](verifying.md)).

- It is shown **once**: in the answer that creates the endpoint (the portal shows it in a dialog,
  the API returns it in `CreateEndpointResponse`). Store it in your receiver's secret store right
  away. relaybox never shows it again, to anyone.
- relaybox keeps it encrypted, and never puts it in logs, the audit trail or support tools.
- Treat it like a password: not in source code, not in tickets, not in chat.

## If a secret leaked

Tell support. A party holding the secret can forge requests your receiver would accept, so until the
leaked secret is out of use, check that each event exists on your side before acting on it. An
endpoint's secret is fixed when the endpoint is made: to stop using a leaked one, create a new
endpoint (its secret is new), move your subscriptions to it, and disable the old one.

## Holding more than one secret

Write receivers to accept a list of secrets, not one. The signature header may carry several `v1`
values, and the SDKs accept a request when any of them matches any secret in the list.
