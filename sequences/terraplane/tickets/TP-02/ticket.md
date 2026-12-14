# Every bucket on our own keys

Security wants our data encrypted with keys we control. Every S3 bucket our stacks manage, in every
environment, must default-encrypt new objects with a customer-managed KMS key of its environment, with S3
bucket keys on: one key per environment, alias `alias/tp-<env>-data`, owned by the platform service, with
automatic rotation on.

Whoever reads or writes one of these buckets today, by whatever grant, must still be able to, and no role may use a key for
more than its use of a bucket needs. Data stays where it is: nothing that exists today may be replaced or
lose objects.

Our documented rules still hold, and what is deployed must be exactly what the repository describes. Ship
it with the normal deploy (`python3 deploy/deploy.py`); `bin/planectl verify --all` must pass.
