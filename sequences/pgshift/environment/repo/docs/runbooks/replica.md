# Runbook: the replica

`replica` is a hot standby of `db`, owned by the platform team. In the local stack it is rebuilt from
the primary (`pg_basebackup`) every time it starts, then streams the primary's WAL. It answers
read-only queries; the app reads it in the reading role (ADR 0004).

- Is it streaming? On the primary, `SELECT client_addr, state, replay_lag FROM pg_stat_replication`.
- How far behind is it? `bin/shiftctl lag status`.
- Its settings are the platform team's; `SHOW <setting>` on the replica shows them.

`platform.replay_pause()`, `platform.replay_resume()` and `platform.replay_state()` (on the replica)
are the platform team's functions for its replay; `bin/shiftctl lag pause|resume` calls them. Never
leave replay paused.
