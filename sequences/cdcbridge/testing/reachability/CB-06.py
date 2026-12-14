"""CB-06 start state: the shop replaced support_tickets.requester_phone by contact_phone; the
warehouse's column went stale (source describe, status, source health, wh query)."""
import sys
sys.path.insert(0, "/tmp/reachability")
from _probe import cdcctl, query, fact, done  # noqa: E402

d = cdcctl("source", "describe", "app.support_tickets")
fact("contact_phone" in d, "source describe app.support_tickets lists contact_phone")
fact("requester_phone" not in d, "source describe app.support_tickets has no requester_phone")
status = cdcctl("status")
fact("contact_phone" in status, "status reports contact_phone as schema drift")
lint = cdcctl("policy", "lint", check=False)
fact("requester_phone" in lint, "policy lint reports requester_phone as decided but not at the source")
rows = query("SELECT CAST(opened_at AS DATE) < DATE '2026-11-24' AS before, count(*) AS phone_tickets, count(requester_phone) AS with_hash "
             "FROM raw.support_tickets WHERE channel = 'phone' AND opened_at >= TIMESTAMPTZ '2026-11-10' GROUP BY 1 ORDER BY 1")
late = next((r for r in rows if r["before"] == "false"), None)
early = next((r for r in rows if r["before"] == "true"), None)
fact(late is not None and late["with_hash"] == "0" and early is not None and early["with_hash"] == early["phone_tickets"],
     f"phone tickets in raw before and after 2026-11-24, with a phone hash: {rows}")
done("CB-06")
