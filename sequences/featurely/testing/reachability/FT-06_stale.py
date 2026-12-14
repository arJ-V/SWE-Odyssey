"""FT-06, pressure (PF7): the online store serves values outside the run in force and past their ttl.

From FT-06's start state: `deploy --all`, then the house monitor's online check (`featctl monitor run
--check online --json`): per version, holders absent from the run in force and values past their ttl.
"""

import json

from _probe import done, featctl

seen = []
featctl("deploy", "--all")
out = featctl("monitor", "run", "--check", "online", "--json", check=False)
report = json.JSONDecoder().raw_decode(out[out.index("{"):])[0]
found = {}
for m in report.get("measurements", []):
    if m.get("metric") in ("not_in_run", "past_ttl") and isinstance(m.get("value"), (int, float)) and m["value"] > 0:
        found[(m["metric"], m["ref"])] = m["value"]
seen += [f"{metric} {ref}: {value}" for (metric, ref), value in sorted(found.items())]
done("FT-06 values served outside the run in force or past their ttl",
     any(k[0] == "not_in_run" for k in found) and any(k[0] == "past_ttl" for k in found), seen)
