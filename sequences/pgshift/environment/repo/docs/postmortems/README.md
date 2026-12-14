# Postmortems

One file per incident, named `<year>-<month>-<slug>.md`, written within a week of it by whoever led the
response and reviewed at the Thursday engineering meeting. They are blameless: they say what the system let
happen, not who pressed the button.

Each has the same sections: **Summary**, **Timeline** (UTC), **What happened**, **Why**, **What went well**,
**Actions** (each with the ADR, runbook or code it changed), and **Lessons**.

| File | Incident |
|---|---|
| `2024-10-migration-ran-twice.md` | A failed deploy's retry ran a migration's data step a second time |
| `2026-06-reprice-in-pence.md` | A price file in pence repriced draft orders a hundredfold |
| `2026-09-stuck-worker.md` | Both worker threads blocked writing letters to the print share |
| `2026-10-partner-redelivery-storm.md` | A slow partner endpoint received every event many times |
| `2026-11-partner-certificate-expired.md` | A partner's expired TLS certificate paused its order events |
