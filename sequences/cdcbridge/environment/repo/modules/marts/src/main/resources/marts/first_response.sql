-- Support: time to first response per ticket, against the desk's targets.
--
-- The desk responds by moving a ticket out of 'open' (taking it, or closing it outright). The
-- shop keeps only a ticket's latest status, so the first move is read from history (ADR 0009):
-- the earliest change received whose status is no longer 'open', at the shop's business time
-- (updated_at), not the bridge's. A ticket opened before the bridge, or read only by a bootstrap
-- or resync, has no such change; if it is closed its close time stands in (response_source
-- 'closed'), otherwise it has had no response yet.
--
-- Targets, in hours, by priority: high 4, normal 24, low 72 (support's targets since 2025; an
-- unknown priority is held to normal's). within_target is NULL while a ticket is unanswered.
CREATE OR REPLACE VIEW marts.first_response AS
WITH moved AS (
    SELECT id, min(updated_at) AS moved_at
    FROM hist.support_tickets_changes
    WHERE _cdc_op IN ('i', 'u') AND status IS DISTINCT FROM 'open' AND status IS NOT NULL
    GROUP BY 1
),
responses AS (
    SELECT t.id AS ticket_id,
           t.channel,
           t.priority,
           t.status,
           t.opened_at,
           coalesce(m.moved_at, t.closed_at) AS first_response_at,
           CASE
               WHEN m.moved_at IS NOT NULL THEN 'history'
               WHEN t.closed_at IS NOT NULL THEN 'closed'
           END AS response_source,
           CASE t.priority WHEN 'high' THEN 4 WHEN 'low' THEN 72 ELSE 24 END AS target_hours
    FROM raw.support_tickets t
    LEFT JOIN moved m ON m.id = t.id
)
SELECT ticket_id,
       channel,
       priority,
       status,
       CAST(opened_at AS DATE) AS opened_on,
       opened_at,
       first_response_at,
       response_source,
       date_diff('minute', opened_at, first_response_at) AS minutes_to_response,
       target_hours,
       CASE
           WHEN first_response_at IS NULL THEN NULL
           ELSE date_diff('minute', opened_at, first_response_at) <= target_hours * 60
       END AS within_target
FROM responses;
