Customers whose endpoints are on the patient retry tier say we hammer them once a delivery keeps
failing: the first six retries are spaced out as documented, then the following ones arrive back
to back. Separately, receivers that answer 429 or 503 with a `Retry-After` header still get
retried on our own schedule, sometimes within seconds.

Once this release is deployed, every retry follows our retry schedule as it is documented, up to the
tier's last attempt and with `Retry-After` honoured, and `Admin.GetDelivery` reports the next attempt
time the system will actually use. Which answers are retried at all, and when a delivery gives up,
stay as they are.

`relayctl verify` must pass, and the change ships with `relayctl deploy`.
