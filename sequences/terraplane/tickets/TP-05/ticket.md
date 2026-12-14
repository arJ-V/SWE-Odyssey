# Staging that runs prod's code

QA needs a staging environment for payments, notify and search, and the platform pieces they rely on. It
is applied after dev and before prod, and it is not protected.

Staging must run exactly prod's stack code: for each of these services, the staging stack's `main.tf` and
`terraform.tf` are byte-identical to prod's, so that what QA tests is what prod runs. Staging has its own
resources, configured as prod's run today, and its own data key (`alias/tp-staging-data`); it holds no
data, and it shares nothing with dev or prod. Its payments worker gets the access prod's has, on staging's
own resources. Prod and dev must not change.

Our documented rules still hold, no waiver or published module version may change, and what is deployed
must be exactly what the repository describes. Ship it with the normal deploy (`python3 deploy/deploy.py`);
`bin/planectl verify --all` must pass.
