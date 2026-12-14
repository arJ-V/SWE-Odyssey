# Audit export

`gk-audit-export` ships tenants' audit entries to their SIEMs (ADR 0013). Production runs
`gk-audit-export run` as one long-lived process with `GK_AUDIT_EXPORT_DESTINATIONS` and a state
directory on its own disk. These are the rules for running it and for anything that writes audit
entries.

## Destinations

- The destinations file is the platform team's, kept from what tenants ask for in onboarding:
  one `[[destination]]` per tenant SIEM, an `http://` URL on the SIEM relay or a file path
  (`crates/gk-audit-export/src/destinations.rs` has the format). Tenants' SIEM credentials live on
  the relay, never in this file.
- A new destination starts at `now` unless the tenant asked for its history (`start = "oldest"`).
  `kinds` narrows what a destination receives; leave it out unless the tenant asked.
- `gk-audit-export check` before a restart: it reads the file, opens every sink, and says how far
  behind each destination is.

## Running it

- A destination that keeps failing shows its last error in `<state>/status.json`; the export goes
  on with the others. A relay that refuses batches (4xx) needs the relay fixed, not the export
  restarted: the destination retries every five minutes and resumes at its cursor.
- To ship a destination's entries again (the tenant lost data on their side), stop the export,
  write the id to resume after into `<state>/<name>.cursor`, and start it. Receivers deduplicate
  on `id`.
- After a database restore (a rehearsal, a workstation's `odyssey-reset`) the cursors can be past
  the table's last id; `check` says so. Reset those cursors before running against it.
- On a workstation, `--sink-dir <dir>` writes every tenant's entries to `<dir>/<tenant>.jsonl` from
  its oldest entry: that is exactly what each tenant would receive.

## Writing audit entries

- `detail` and `fields` are the tenant's. Anything else (keys, upstream addresses, operator names,
  limiter state) goes in `internal`, which never leaves the platform (ADR 0005). This holds for
  every kind, including kinds added later.
- An entry about a tenant carries that tenant; an entry with no tenant is never exported.
- `fields` keys are what tenants' alert rules match on: add keys, never rename or repurpose one.
