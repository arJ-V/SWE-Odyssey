"""CB-05 start state: the gaps in meta.applied_batches, the DR feed's slot that still holds them, the
audit slot, all with house tools (source slots, lag --history --batches, source peek)."""
import sys
sys.path.insert(0, "/tmp/reachability")
import re  # noqa: E402
from _probe import cdcctl, query, fact, done  # noqa: E402

slots = cdcctl("source", "slots")
fact(re.search(r"cdcbridge_dr\s+pgoutput", slots) is not None, "source slots lists cdcbridge_dr (pgoutput)")
fact(re.search(r"ledger_audit\s+test_decoding", slots) is not None, "source slots lists ledger_audit (test_decoding)")
gaps = query("SELECT batch_id, after_lsn, prev_through FROM (SELECT batch_id, after_lsn, "
             "lag(through_lsn) OVER (PARTITION BY slot ORDER BY batch_id) AS prev_through FROM meta.applied_batches) WHERE after_lsn > prev_through ORDER BY batch_id")
fact(len(gaps) >= 2, f"meta.applied_batches has {len(gaps)} batch(es) starting past the previous one's end: {[g['batch_id'] for g in gaps]}")
first = int(gaps[0]["batch_id"]) if gaps else None
if first is not None:
    page = cdcctl("lag", "--history", "--batches", "--from-batch", str(first - 1), "--limit", "3")
    fact(str(first) in page, f"lag --history --batches shows batch {first} and the one before it")
peek = cdcctl("source", "peek", "--slot", "cdcbridge_dr", "--limit", "20000", check=False)
updates = sum(1 for l in peek.splitlines() if "UPDATE app.payments" in l)
fact(updates > 0, f"source peek --slot cdcbridge_dr decodes payment updates without moving the slot ({updates} in the first 20,000 changes)")
fact(cdcctl("source", "slots") == slots, "the slots did not move")
audit = cdcctl("source", "peek", "--slot", "ledger_audit", "--limit", "1", check=False)
fact("test_decoding" in audit or "ERROR" in audit.upper() or "pgoutput" in audit, "a pgoutput peek of ledger_audit fails (it is a test_decoding slot)")
done("CB-05")
