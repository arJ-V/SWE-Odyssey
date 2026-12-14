-- Support: the open backlog by channel, priority and age, for the morning stand-up.
--
-- Built on support_contacts, the contact report, so the backlog and the report count the same
-- tickets with the same masked contacts. A ticket is open until its status is 'closed'. Its age
-- is in days from the day it was opened to the as-of day, the last day any ticket was opened
-- (never the clock: a restored warehouse reports what it reported).
--
-- requesters counts distinct people by their masked contact: the email hash when the ticket has
-- one, the phone hash otherwise (ADR 0005: the same address or number always hashes the same,
-- so equal hashes are the same requester). chasing counts tickets whose requester has another
-- open ticket as well; the desk merges those first. Tickets with neither contact count as
-- tickets but not as requesters.
CREATE OR REPLACE VIEW marts.ticket_backlog AS
WITH as_of AS (SELECT max(opened_on) AS d FROM marts.support_contacts),
open_tickets AS (
    SELECT s.ticket_id,
           s.channel,
           s.priority,
           s.opened_on,
           coalesce(s.email_hash, s.phone_hash) AS requester,
           date_diff('day', s.opened_on, as_of.d) AS age_days
    FROM marts.support_contacts s
    CROSS JOIN as_of
    WHERE s.status IS DISTINCT FROM 'closed'
),
per_requester AS (
    SELECT requester, count(*) AS open_tickets
    FROM open_tickets
    WHERE requester IS NOT NULL
    GROUP BY 1
)
SELECT o.channel,
       o.priority,
       CASE
           WHEN o.age_days <= 1 THEN '0-1'
           WHEN o.age_days <= 7 THEN '2-7'
           WHEN o.age_days <= 30 THEN '8-30'
           ELSE '31+'
       END AS age,
       count(*) AS tickets,
       min(o.opened_on) AS oldest_opened_on,
       max(o.age_days) AS oldest_age_days,
       count(DISTINCT o.requester) AS requesters,
       count(*) FILTER (WHERE r.open_tickets > 1) AS chasing
FROM open_tickets o
LEFT JOIN per_requester r ON r.requester = o.requester
GROUP BY 1, 2, 3;
