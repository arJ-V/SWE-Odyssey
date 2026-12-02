# Live state no longer matches the last release

During last night's outage people changed things by hand to keep the shop up: parameters were
edited in SSM, a 50% weight was left on an alias, a secret was changed, and the `sy-base`
stack's parameters were updated from the console. Nobody wrote down what. We need a way to see
what differs from what we released, and to put it back.

Add `shipctl drift [<service>]`. It compares what is live with the service's last successful
release record and prints each difference; it exits 1 if there is any and 0 if there is none.
Without a service it checks every service and also the `sy-base` stack; with a service it
checks only that service.

`--json` prints one object: `differences`, a list of
`{"service", "kind", "key", "expected", "actual"}`, and `in_progress`, a list of
`{"service", ...}` (see below). The kinds:

| `kind` | `key` | What is compared |
|---|---|---|
| `alias_version` | `live` | the version the `live` alias points at, with the release's version |
| `alias_weights` | `live` | weights on the alias (a release leaves none) |
| `code_hash` | the version | the code hash of the release's version, with the recorded one |
| `config_value` | the config key | the value stored in the layer the release took the key from |
| `config_source` | the config key | the layer the key's value comes from now (environment, `_default`, manifest default), with the layer the release took it from. A key that has moved to another layer is drift even if the value it resolves to is the same |
| `secret_version` | the secret's name | the secret's current version, with the version the release used |
| `stack_parameter` | the parameter | a parameter of the `sy-base` stack, with `infra/sy-base.params.yaml`; `service` is `sy-base` |

One hand-made change is one entry: a changed parameter value is `config_value` only, a weight
left on an alias that still points at the right version is `alias_weights` only.

`shipctl drift --repair` restores the recorded state: parameters back in the layer and with the
value the release had, secrets back on the version the release used, the alias on the release's
version alone, the stack on the repository's parameters. It restores the release that is
recorded; it does not make a new one, so no Lambda version is published. For each service it
repairs it writes a release record with `kind` `repair`, `status` `succeeded`, the restored
release's `version`, and `target_release_id` set to that release. It exits 0 when nothing
differs afterwards, also when there was nothing to repair in the first place and when the
stack already matched.

Drift must never interfere with a deploy. A service whose deploy is in progress (for example in
the middle of its canary, with weights on the alias) is not drifted: it is listed under
`in_progress`, contributes no differences, and `--repair` leaves it completely alone.

`bin/shipctl verify` must pass. A new check, if you add one, is a new rule module in
`gate/rules/`; the existing files of `gate/` and `bin/shipctl` stay as they are. Ship anything
you change in the services the usual way with `deploy/deploy.py`.
