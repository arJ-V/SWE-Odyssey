# Remove the legacy push path

`svc-notify` is the last service released with `shipctl push --force`, which overwrites the
function in place and bypasses everything the pipeline has learned to do: health checks,
canaries, the lock, release records, rollback, typed configuration checks. Its route on
`EdgeAPI` still invokes the function itself rather than a released version. Bring it onto the
normal pipeline and remove the push path.

Done means:

- `svc-notify` is released like the other services: it has a complete manifest (a health check;
  `release_number` 1) and a `live` alias on a version built from this repository, and
  `shipctl deploy svc-notify` releases it through all the stages, the canary included: the
  release record of such a deploy carries canary counts for the version it released.
- `GET /notify` on `EdgeAPI` goes through the `live` alias like the other routes: the version
  that answers (`python3 tools/call_service.py notify --info`) is the one the alias points at,
  and the `prod` stage has a stage variable with the value `svc-notify:live`. The other three
  routes keep answering from their aliases.
- API Gateway may no longer invoke `svc-notify` without the alias: the function's own resource
  policy has no statement for API Gateway, and the policy of its `live` alias has one.
- The service stays reachable throughout, during your change and afterwards: while a release
  of `svc-notify` is in progress, `python3 tools/call_service.py notify to=someone@example.test`
  keeps answering 200.
- `shipctl push` no longer exists (`shipctl push --force svc-notify` is an unknown command and
  `shipctl --help` does not list it), and nothing in the repository can still overwrite a
  function in place.
- `shipctl verify` fails for any route in `edge/routes.yaml` that reaches a function without
  the alias (the finding names `edge/routes.yaml` and the route). A new check is a new rule
  module in `gate/rules/`; the existing files of `gate/` and `bin/shipctl` stay as they are.

`bin/shipctl verify` must pass, and everything has to be shipped the usual way with
`deploy/deploy.py`, so that what is live is built from the repository as you leave it.
