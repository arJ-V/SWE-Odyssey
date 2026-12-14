"""FT-05, L (PF4): the refunds service's bucket no longer holds its oldest batch files; the manifest
still lists them and the offline store holds their events.

From FT-05's start state: `deploy --all`, `landing ls --source refunds`, `landing show` of the first
refunds batch (an error), and `featctl query` of raw.batches and raw.events for it.
"""

import json

from _probe import done, featctl

seen = []
featctl("deploy", "--all")
lines = featctl("landing", "ls", "--source", "refunds").splitlines()
first = lines[0].split()[4]
shown = featctl("landing", "show", first, check=False)
seen.append(f"landing show {first}: {shown.strip().splitlines()[-1][:200]}")
rows = json.loads(featctl("query", f"SELECT count(*) FROM raw.events WHERE source = 'refunds' AND batch_id = '{first}'",
                          "--json"))["rows"]
seen.append(f"raw.events rows of {first}: {rows[0][0]}")
gone = json.loads(featctl("query", "SELECT min(landed_at), max(landed_at), count(*) FROM raw.batches WHERE source = 'refunds'",
                          "--json"))["rows"][0]
seen.append(f"refunds batches in raw.batches (first landed, last landed, count): {gone}")
done("FT-05 refunds batch files gone, events in the offline store", "does not exist" in shown and rows[0][0] > 0, seen)
