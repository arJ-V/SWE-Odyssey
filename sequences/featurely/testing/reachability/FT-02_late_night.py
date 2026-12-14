"""FT-02, L (PF12): the runs of 2026-02-24 were computed at 09:41Z, hours after the served_from meta.runs
records for them (C + lag); production's other nightly runs were computed at 00:10Z. The online store
served the runs of 02-23 until then.

From FT-02's start state: `deploy --all`, then `featctl query` of each night's computed_at against its
served_from (every run since production's first night, no date picked out).
"""

import json

from _probe import done, featctl

seen = []
featctl("deploy", "--all")
rows = json.loads(featctl("query", """SELECT strftime(as_of, '%Y-%m-%d') AS cutoff, min(computed_at), max(computed_at),
                                             min(served_from), count(*) FROM meta.runs
                                       WHERE as_of >= TIMESTAMP '2026-02-17' AND ref NOT LIKE 'customer_spend%'
                                       GROUP BY 1 ORDER BY 1""", "--json"))["rows"]
seen += [f"cutoff {r[0]}: computed {r[1]}..{r[2]}, first served_from {r[3]}, {r[4]} run(s)" for r in rows]
late = [r[0] for r in rows if str(r[1])[11:16] > str(r[3])[11:16] and str(r[1])[:10] == r[0]]
seen.append(f"nights computed after their recorded served_from: {late}")
done("FT-02 the runs of 24 February computed at 09:41Z", late == ["2026-02-24"]
     and any(r[0] == "2026-02-24" and "09:41" in str(r[1]) for r in rows), seen)
