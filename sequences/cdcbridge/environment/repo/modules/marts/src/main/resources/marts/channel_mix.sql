-- Support: how customers reach the desk, per month and channel, and how often they come back.
--
-- Built on support_contacts (one row per ticket, masked contacts). share is the channel's part of
-- the month's tickets. requesters counts distinct people by masked contact (email hash, else
-- phone hash; ADR 0005: equal hashes are the same person). A ticket is a repeat contact when the
-- same requester opened another ticket in the 30 days before it, on any channel: the desk's
-- measure of problems not solved the first time. Tickets with no contact cannot be repeats and
-- are not requesters.
CREATE OR REPLACE VIEW marts.channel_mix AS
WITH t AS (
    SELECT ticket_id,
           channel,
           priority,
           status,
           opened_on,
           date_trunc('month', opened_on)::DATE AS month,
           coalesce(email_hash, phone_hash) AS requester
    FROM marts.support_contacts
),
repeats AS (
    SELECT DISTINCT a.ticket_id
    FROM t a
    JOIN t b
      ON b.requester = a.requester
     AND b.ticket_id <> a.ticket_id
     AND b.opened_on <= a.opened_on
     AND b.opened_on >= a.opened_on - INTERVAL 30 DAY
     AND (b.opened_on < a.opened_on OR b.ticket_id < a.ticket_id)
    WHERE a.requester IS NOT NULL
),
per_channel AS (
    SELECT t.month,
           t.channel,
           count(*) AS tickets,
           count(*) FILTER (WHERE t.priority = 'high') AS high_priority,
           count(*) FILTER (WHERE t.status = 'closed') AS closed,
           count(DISTINCT t.requester) AS requesters,
           count(r.ticket_id) AS repeat_contacts
    FROM t
    LEFT JOIN repeats r ON r.ticket_id = t.ticket_id
    GROUP BY 1, 2
)
SELECT month,
       channel,
       tickets,
       round(tickets / sum(tickets) OVER (PARTITION BY month), 4) AS share,
       high_priority,
       closed,
       requesters,
       repeat_contacts,
       round(repeat_contacts / tickets, 4) AS repeat_rate
FROM per_channel;
