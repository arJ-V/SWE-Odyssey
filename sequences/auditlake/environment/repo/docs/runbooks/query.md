# Runbook: the query API

`GET /events` on REST API `QueryAPI`, stage `prod`. Inside the environment a stage is reached at

```
$AWS_ENDPOINT_URL/restapis/<api id>/prod/_user_request_/events
```

and the API id comes from `aws apigateway get-rest-apis`. No AWS credentials are needed to call it.

| Parameter | |
|---|---|
| `tenant` | required |
| `from`, `to` | required; timestamps (`2026-03-09T14:00:00Z`) or dates (midnight UTC). `from` is inclusive, `to` exclusive, at most 31 days apart |
| `type` | optional; one event type |
| `reveal` | optional; `true` returns personal values instead of tokens. Needs the tenant's admin key in the `X-Admin-Key` header, otherwise 403 |
| `source` | optional; `legacy` answers from the clear-text copy in `al-legacy-raw` |

The answer is `{"events": [...], "count": n}` with the events in time order. A response body may
not exceed 1 MB; a query whose result is larger is refused with 413.

## Admin keys of the development tenants

| Tenant | Admin key |
|---|---|
| `t-acme` | `adm-acme-4f1c9e7a` |
| `t-borealis` | `adm-borealis-91d0c2b5` |
| `t-harbor` | `adm-harbor-6be83f10` |
| `t-nimbus` | `adm-nimbus-c57a2e44` |

Only their SHA-256 is in `policy/tenants.yaml`.

```sh
curl -s -H 'X-Admin-Key: adm-acme-4f1c9e7a' \
  "$URL?tenant=t-acme&from=2026-03-09&to=2026-03-10&type=user.login&reveal=true"
```
