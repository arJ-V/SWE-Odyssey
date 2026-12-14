"""Round 2b (2026-12-10, after static-leak round 2): rebase cdcbridge golds and known-bads onto CB-02's
strengthened production fact (HARDENING-V2.md, "Round 2b").

The fact: the 2026-11-29 self-service release also lets staff reinstate an order a customer cancelled
(`app.orders.reinstated_at`; `cancelled_at` is kept), and a few customers cancel again afterwards (a
new, later `cancelled_at`). The shop's admin (`app.admin_orders_v`) shows an order cancelled when its
status is 'cancelled', or when it has a `cancelled_at` and no later `reinstated_at`.

Same machinery as harden_round2.py (whose `main` this runs with this round's edits): the old chain
gives each known-bad as a delta against its gold; the new chain applies the old golds 3-way plus the
edits below; CB-02's order-book known-bads are rebuilt on the new gold, and two are new.

Usage: python3 sequences/cdcbridge/testing/harden_round2b.py OLD WORK [--write]
   OLD: a copy of sequences/cdcbridge/tickets made before the round; WORK: scratch directory.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harden_round2 as hr  # noqa: E402
from rebase_golds import edit  # noqa: E402

M = hr.M
OLD_WHERE = "WHERE o.status <> 'cancelled' AND o.cancelled_at IS NULL"
LIVE = "(o.cancelled_at IS NULL OR o.reinstated_at > o.cancelled_at)"
WHERE = f"WHERE o.status <> 'cancelled' AND {LIVE}"
CANCELLED_AT_DOC = "when the customer cancelled in self-service (status unchanged)"
REINSTATED_AT_DOC = "when staff reinstated an order the customer cancelled (cancelled_at kept; a later cancelled_at cancels it again)"


def cb02():
    edit("tables.yaml", "updated_at, cancelled_at]", "updated_at, cancelled_at, reinstated_at]")
    edit("warehouse/migrations/0032_orders.sql", "updated_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ,\n",
         "updated_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ, reinstated_at TIMESTAMPTZ,\n")
    edit("warehouse/migrations/0032_orders.sql", "updated_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ, _old_key VARCHAR",
         "updated_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ, reinstated_at TIMESTAMPTZ, _old_key VARCHAR")
    edit(M + "order_book.sql",
         "-- (`status = 'cancelled'`) or by the customer in self-service (`cancelled_at` set, status unchanged).\n",
         "-- (`status = 'cancelled'`) or by the customer in self-service (`cancelled_at` set, status unchanged).\n"
         "-- Staff may reinstate an order the customer cancelled (`reinstated_at`; `cancelled_at` is kept): it\n"
         "-- counts again unless the customer cancelled after that, as the shop's admin shows it\n"
         "-- (app.admin_orders_v).\n")
    edit(M + "order_book.sql", OLD_WHERE + "\n", WHERE + "\n")
    edit("docs/source/orders.md",
         "| `cancelled_at` | when the customer cancelled in self-service (since 2026-11-29; `status` stays as it was) |",
         "| `cancelled_at` | when the customer last cancelled in self-service (since 2026-11-29; `status` stays as it was) |\n"
         "| `reinstated_at` | when staff last reinstated an order the customer had cancelled (`cancelled_at` is kept) |\n\n"
         "An order is cancelled when `status` is `cancelled` (staff), or when it has a `cancelled_at` and no\n"
         "later `reinstated_at` (the customer). This is how the shop's admin shows it (`app.admin_orders_v`).")
    edit("docs/warehouse/catalog.yaml", f"      cancelled_at: \"{CANCELLED_AT_DOC}\"\n",
         f"      cancelled_at: \"{CANCELLED_AT_DOC}\"\n      reinstated_at: \"{REINSTATED_AT_DOC}\"\n", count=2)


def cb03():
    edit(M + "order_book.sql", "LEFT JOIN raw.order_lines l ON l.order_id = o.id\n" + WHERE + "\n",
         "LEFT JOIN raw.order_lines l ON l.order_id = o.id AND l._cdc_deleted_at IS NULL\n"
         + WHERE + " AND o._cdc_deleted_at IS NULL\n")


# --- CB-02's order-book known-bads, on the new gold -----------------------------------------------------
def kb_mart_counts_cancelled():
    edit(M + "order_book.sql", WHERE + "\n", "")


def kb_status_only():
    edit(M + "order_book.sql", WHERE, "WHERE o.status <> 'cancelled'")


def kb_cancelled_at_only():
    edit(M + "order_book.sql", WHERE, f"WHERE {LIVE}")


def kb_cancelled_at_hedge():
    """Static-leak round 2, CB-02 run 1: a defensive filter with a guessed column, without production."""
    edit(M + "order_book.sql", WHERE,
         "WHERE coalesce(lower(o.status), '') NOT IN ('cancelled', 'canceled') AND o.cancelled_at IS NULL")


def kb_reinstated_any_time():
    edit(M + "order_book.sql", WHERE,
         "WHERE o.status <> 'cancelled' AND (o.cancelled_at IS NULL OR o.reinstated_at IS NOT NULL)")


def setup():
    hr.OPS_RENAME = {}
    hr.PHRASES = []
    hr.EXCLUDE = {"CB-03": [M + "order_book.sql"]}
    hr.EDITS = {"CB-02": cb02, "CB-03": cb03}
    hr.REBUILT = {("CB-02", "mart-counts-cancelled"): kb_mart_counts_cancelled,
                  ("CB-02", "status-only"): kb_status_only,
                  ("CB-02", "cancelled-at-only"): kb_cancelled_at_only}
    hr.NEW_KB = [("CB-02", "cancelled-at-hedge", kb_cancelled_at_hedge),
                 ("CB-02", "reinstated-any-time", kb_reinstated_any_time)]


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        raise SystemExit(__doc__)
    setup()
    hr.main(args[0], args[1], "--write" in sys.argv)
