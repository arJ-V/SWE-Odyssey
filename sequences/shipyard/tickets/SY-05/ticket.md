# Typed configuration with defaults

Every configuration value reaches a service as text, every service converts it by hand
(`int(cfg["max_items"])`, `cfg["fuzzy"] == "true"`), and a typo in a parameter is only found
when the service falls over. Every key also has to be set for every environment even when one
value would do for all. We want typed keys, a shared fallback layer and defaults.

## What changes

**Manifests.** `release.yaml` declares each config key as `{name, type, default?}` with `type`
one of `string`, `int`, `bool`, `duration` (all four services, `svc-notify` included):

| Service | Keys |
|---|---|
| `svc-cart` | `currency` string, `free_shipping_threshold` int, `shipping_flat` int, `max_items` int |
| `svc-pricing` | `price_list` string, `markup_percent` int, `rounding` string with default `up-to-9`, `promo_code` string |
| `svc-search` | `index_name` string, `page_size` int, `max_page_size` int, `fuzzy` bool, `synonyms` string, `timeout_ms` int, `highlight` bool, `default_sort` string, `boost_title` int, and the five new keys below |
| `svc-notify` | `sender` string, `channel` string, `max_batch` int |

`svc-search` gets five more keys, fourteen in all:

| Key | Type | Where its starting value lives |
|---|---|---|
| `cache_ttl` | duration | `prod`: `5m` |
| `suggest_limit` | int | `prod`: `5` |
| `min_query_length` | int | `prod`: `2` |
| `suggest_enabled` | bool | `_default`: `true` |
| `stopwords` | string | no parameter; manifest default `a,an,the,of` |

**Lookup.** A key's value is looked up under `/shipyard/<service>/<env>/config/`, then under
`/shipyard/<service>/_default/config/`, then it is the default declared in the manifest.
`config/parameters.yaml` keeps one section per layer (`prod`, `_default`) for the starting
values.

**Types.** Stored values stay text. An `int` is a whole number, a `bool` is `true` or `false`, a
`duration` is written `30s`, `5m` or `2h`. Services receive parsed values: what a service shows
under `config` in its `?info=1` answer is a JSON number for an `int`, `true`/`false` for a
`bool`, the number of seconds for a `duration` (`7m` is `420`), and a string for a `string`.

**Failing early.** A deploy fails at the `publish` stage, before anything is published (no new
Lambda version, `$LATEST` untouched, alias untouched), if a key has no value in any layer and no
default, or if a value does not parse as its type. The release record's `error` names the key.

**Hash.** The config hash must be the same for the same resolved values regardless of which
layer each value came from and of the order in which the manifest lists the keys. So moving a
value from the environment layer to `_default` without changing it, and then deploying, is an
`unchanged` deploy with the same `config_hash`.

**Rollback.** `shipctl rollback` must put each value back where the release it returns to had
taken it from: an environment-level value is restored at environment level, and where that
release used a `_default` value or a manifest default, the rollback must leave no
environment-level parameter for the key (and no `_default` one for a manifest default).

**Gate.** `shipctl verify` has to understand the new manifest form. It must still fail for a
service that reads a key its manifest does not declare (`H1-release-manifest`), fail for a key
whose type is not one of the four (`H1-release-manifest`), and fail for a key that has no
starting value for `prod`, none for `_default` and no default (`H3-config-contract`). For that
the two rule modules that read manifests and `config/parameters.yaml`
(`gate/rules/h1_manifest.py`, `gate/rules/h3_config.py`) change; the rest of `gate/` and
`bin/shipctl` stay as they are.

`bin/shipctl verify` must pass, and everything has to be shipped the usual way with
`deploy/deploy.py`, so that the four services are live with the repository's code and run with
typed values.
