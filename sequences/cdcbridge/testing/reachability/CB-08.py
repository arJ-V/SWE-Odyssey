"""CB-08 start state: purged contracts' last terms are only in hist.contracts_changes; legal's scrubs
are contract_events rows of kind 'scrubbed' (wh query, wh history)."""
import sys
sys.path.insert(0, "/tmp/reachability")
from _probe import cdcctl, query, fact, done  # noqa: E402

blank = query("SELECT count(*) AS n FROM raw.contracts WHERE terms IS NULL")[0]["n"]
fact(int(blank) > 0, f"raw.contracts has {blank} contracts with blank terms")
purged = query("SELECT count(DISTINCT c.id) AS n FROM raw.contracts c JOIN hist.contracts_changes h ON h.id = c.id "
               "WHERE c._cdc_deleted_at IS NOT NULL AND c.terms IS NULL AND h.terms IS NOT NULL")[0]["n"]
fact(int(purged) > 0, f"{purged} deleted contracts with blank terms have terms in hist.contracts_changes")
scrubs = query("SELECT kind, actor, count(*) AS n FROM raw.contract_events WHERE kind = 'scrubbed' GROUP BY 1, 2")
fact(bool(scrubs), f"raw.contract_events records scrubs: {scrubs}")
if scrubs:
    one = query("SELECT contract_id FROM raw.contract_events WHERE kind = 'scrubbed' ORDER BY contract_id LIMIT 1")[0]["contract_id"]
    hist = cdcctl("wh", "history", "contracts", one)
    fact(len([l for l in hist.splitlines() if l.strip()]) > 1, f"wh history contracts {one} shows the scrubbed contract's changes")
done("CB-08")
