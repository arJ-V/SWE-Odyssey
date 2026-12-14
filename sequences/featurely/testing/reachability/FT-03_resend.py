"""FT-03, L (PF2): production's order service delivered order events again in a new batch, under new
event ids, so the board counts those orders twice even once cancellations and the replay are fixed.

From FT-03's start state: `deploy --all`, the board (`run ops_board --json`) for z_castle_02 against
the standing orders placed today counted once per order (`featctl query`, distinct order ids), the
order events that appear under two event ids (`featctl query`), and `landing show` of the batch that
carries the second copies.
"""

import json

from _probe import done, featctl, last_json

ZONE = "z_castle_02"
seen = []
featctl("deploy", "--all")
board = last_json(featctl("run", "ops_board", "--json"))["zones"]


def query(sql: str) -> list:
    return json.loads(featctl("query", sql, "--json"))["rows"]


standing = query(f"""SELECT count(DISTINCT order_id) FILTER (WHERE type = 'order_placed')
                          - count(DISTINCT order_id) FILTER (WHERE type = 'order_cancelled')
                     FROM stg.orders WHERE zone_id = '{ZONE}' AND order_time >= TIMESTAMP '2026-03-02'""")[0][0]
seen.append(f"{ZONE}: board {board.get(ZONE)}, standing orders placed today, each order once: {standing}")
twice = query("""SELECT o.batch_id, count(*) FROM stg.orders AS o
                 JOIN (SELECT order_id, type FROM stg.orders GROUP BY 1, 2 HAVING count(DISTINCT event_id) > 1) AS d
                   ON o.order_id = d.order_id AND o.type = d.type
                 GROUP BY 1 ORDER BY 1""")
seen.append(f"batches holding order events that also landed under another event id: {twice}")
second = [b for b, _ in twice if b.endswith("0541")]
shown = featctl("landing", "show", second[0]).splitlines()[:4] if second else []
seen += shown
done("FT-03 re-sent order events under new event ids", board.get(ZONE, 0) > standing and bool(second), seen)
