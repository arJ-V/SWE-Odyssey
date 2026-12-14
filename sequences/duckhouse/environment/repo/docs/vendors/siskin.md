# Siskin (product analytics)

Written when we connected Siskin (2025-04). Siskin delivers product events as Parquet, two files a
day, into `siskin/events/dt=YYYY-MM-DD/part-<n>.parquet`.

| Column | Type | What |
|---|---|---|
| `org_id` | INT64 | the organization: the CRM account number (without the `RB-` prefix or padding); `0` is an anonymous visitor |
| `event_id` | INT64 | Siskin's event id |
| `user_id`, `user_email` | text | who did it |
| `event_name` | text | what happened (`seeds/siskin_event_catalog.csv` says which count as activity) |
| `event_ts_ms` | INT64 | when, in epoch milliseconds |
| `props` | text | JSON properties |

Our staff use the product as `@corp.example` users; Siskin's own uptime monitors appear as `synth-`
users. Staging flags both.
