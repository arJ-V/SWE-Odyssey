# Postmortem: the finance export used UTC days for stores (2025-11-05)

**Impact.** For the stores in Berlin and Amsterdam, orders between 23:00 and 24:00 UTC were
exported on the wrong day for three weeks; the daily reconciliation was off by a few orders.

**What happened.** The export selected orders by UTC date instead of the store's local day.

**What we changed.** The export selects each store's orders by its local day (`eventtime.Day.Start`
and `End` in the store's zone; ADR 0004, 0011). Refunds stay by UTC day, as payments books them.
Fixed in the same week; the affected days were re-exported.
