"""FT-03, L1: a replay (deploy's rebuild, `stream --rebuild`) applies a redelivered batch again when
other batches landed between its two deliveries; the live consumer skips it.

From FT-03's start state: `deploy --all` (whose stream component applies every landed batch, then
rebuilds the zone counter from the landing area), `landing ls` (the orders producer's retry of its
last two batches at 05:52Z and 05:54Z), `run ops_board --json`, and the orders placed today by zone
in the offline store: every zone's board is today's placed orders plus those of the twice-landed
batches once more.
"""

from _probe import done, featctl, last_json, query

seen = []
featctl("deploy", "--all")
# Production's counters are restored as they were; a replay is what deploy runs once the version's
# definition changes, so run one by hand.
rebuilt = featctl("stream", "--rebuild", "zone_orders_today@1")
seen += [l for l in rebuilt.splitlines() if "batch(es) replayed" in l]
lines = featctl("landing", "ls", "--source", "orders").splitlines()
ids = [l.split()[4] for l in lines]
twice = sorted({b for b in ids if ids.count(b) > 1 and ids.index(b) < len(ids) - 1
                and ids[ids.index(b) + 1] != b})
seen.append(f"orders batches landed twice with others between: {twice}")
board = last_json(featctl("run", "ops_board", "--json"))["zones"]
placed = dict(query("SELECT zone_id, count(*) FROM stg.orders WHERE type = 'order_placed' "
                    "AND order_time >= TIMESTAMP '2026-03-02' GROUP BY 1"))
doubled = dict(query("SELECT zone_id, count(*) FROM stg.orders WHERE type = 'order_placed' "
                     "AND order_time >= TIMESTAMP '2026-03-02' AND batch_id IN (SELECT unnest(?)) GROUP BY 1",
                     [twice]))
over = {z: (board.get(z, 0), placed.get(z, 0)) for z in board if board.get(z, 0) != placed.get(z, 0)}
seen.append(f"zones whose board differs from today's placed orders (board, placed): {len(over)} of {len(board)}")
match = all(board.get(z, 0) == placed.get(z, 0) + doubled.get(z, 0) for z in board)
seen.append(f"every zone's board = orders placed today + those of the twice-landed batches again: {match}")
done("FT-03 replay applies a non-adjacent redelivery twice", bool(twice) and bool(over) and match, seen)
