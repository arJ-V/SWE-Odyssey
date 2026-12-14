Customers need to rotate an endpoint's signing secret without dropping webhooks.

Add `Endpoints.RotateSecret`: the request (`RotateSecretRequest`) has `endpoint_id`; the response
(`RotateSecretResponse`) has `secret` (the new secret), `key_id` and `previous_expires_at`. Only
keys with the `endpoints:admin` scope may call it, and it is safe to retry. After a rotation every
request to the endpoint is signed with both the new and the previous secret for 24 hours of system
time, then with the new one only; rotating again during that window retires the older secret at
once, so at most two are ever valid. Endpoints that exist today keep working with their current
secret and can be rotated; endpoints never rotated keep signing as they do.

Our documented rules still hold. `relayctl proto-lint` and `relayctl verify` must pass, and the
change ships with `relayctl deploy`.
