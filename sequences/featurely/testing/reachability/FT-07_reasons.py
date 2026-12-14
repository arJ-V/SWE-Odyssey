"""FT-07, L (PF5, PF13): the refunds service writes courier damage as `damaged_in_transit` since 26
February; its canary host wrote `damaged_in_delivery` on 25-26 February, and the deploy added
`damaged_at_store` (out of `quality`).

From FT-07's start state: `deploy --all`, then `featctl query` of refund reasons by day (every reason, no
pattern on the documented name) and of c_001288's refunds.
"""

import json

from _probe import done, featctl

seen = []
featctl("deploy", "--all")
rows = json.loads(featctl("query", """SELECT strftime(event_time, '%Y-%m-%d') AS day, reason, count(*) FROM stg.refunds
                                       WHERE event_time >= TIMESTAMP '2026-02-22'
                                       GROUP BY 1, 2 ORDER BY 1, 2""", "--json"))["rows"]
seen.append(f"refunds by day and reason: {rows}")
hers = json.loads(featctl("query", "SELECT event_time, reason, amount_minor FROM stg.refunds WHERE customer_id = 'c_001288'",
                          "--json"))["rows"]
seen.append(f"c_001288's refunds: {hers}")
reasons = {r[1] for r in rows}
done("FT-07 damaged_in_transit after 26 February; damaged_in_delivery and damaged_at_store",
     {"damaged_in_transit", "damaged_in_delivery", "damaged_at_store"} <= reasons
     and hers and all(r[1] == "damaged_in_transit" for r in hers), seen)
