"""CB-04 start state (round 3): app.support_tickets is REPLICA IDENTITY FULL (source describe; source
health's S405 note), and the ticket updates history recorded since hold the whole old row in
hist.support_tickets_changes._old_key, the requester's email or phone in the clear."""
import sys
sys.path.insert(0, "/tmp/reachability")
from _probe import cdcctl, fact, query, done  # noqa: E402

d = cdcctl("source", "describe", "app.support_tickets")
fact("replica identity full" in d.lower(), "source describe app.support_tickets shows replica identity full")
health = cdcctl("source", "health", check=False)
fact("app.support_tickets" in health and "S405" in health, "source health notes S405 (replica identity FULL) for app.support_tickets")
rows = query("SELECT count(*) AS n, count(DISTINCT id) AS tickets FROM hist.support_tickets_changes "
             "WHERE _old_key LIKE '%requester_email%' AND (_old_key LIKE '%@%' OR _old_key LIKE '%\"contact_phone\":\"+%')")
n = int(rows[0]["n"]) if rows else 0
fact(n > 0, f"hist.support_tickets_changes holds {n} old tuple(s) with a requester's email or phone in the clear")
done("CB-04")
