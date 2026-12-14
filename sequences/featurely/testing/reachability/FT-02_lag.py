"""FT-02, L1: each batch version's lag lives in its registry entry and in meta.runs (served_from), and
they differ: customer_days_since_last_order@2's run is served three hours after its cutoff, the other
customer features' half an hour after. ADR 0002 states the rule, without the numbers.

From FT-02's start state: `deploy --all`, then `meta.runs` (served_from - as_of per version), then the
online job run at 01:00Z on 2 March (`materialize --online` with FEATURELY_NOW): the days-since
version still loads its run of 1 March while the others load 2 March's.
"""

from _probe import done, featctl, query

seen = []
featctl("deploy", "--all")
lags = dict(query("SELECT ref, max(served_from - as_of) FROM meta.runs GROUP BY ref ORDER BY ref"))
seen += [f"meta.runs {ref}: served_from = as_of + {lag}" for ref, lag in lags.items()]
show = featctl("registry", "show", "customer_days_since_last_order@2")
seen += [f"registry show: {line.strip()}" for line in show.splitlines() if "lag" in line]
online = featctl("materialize", "--online", env={"FEATURELY_NOW": "2026-03-02T01:00:00Z"})
runs = {line.split()[1].rstrip(":"): line.split()[3].rstrip(",") for line in online.splitlines()
        if line.startswith("[online]") and " run " in line}
seen += [f"materialize --online at 01:00Z: {ref} run {cutoff}" for ref, cutoff in sorted(runs.items())]
featctl("materialize", "--online")                                    # back to the clock's 06:00Z
held = (str(lags.get("customer_days_since_last_order@2")) == "3:00:00"
        and str(lags.get("customer_sessions_30d@1")) == "0:30:00"
        and runs.get("customer_days_since_last_order@2", "").startswith("2026-03-01")
        and runs.get("customer_sessions_30d@1", "").startswith("2026-03-02"))
done("FT-02 lag differs per version (registry entry, meta.runs)", held, seen)
