-- Support: the contact report. One row per ticket with the requester's masked contact details
-- (the helpdesk takes an email address for web and email tickets and a phone number for calls).
CREATE OR REPLACE VIEW marts.support_contacts AS
SELECT t.id AS ticket_id,
       t.channel,
       CAST(t.opened_at AS DATE) AS opened_on,
       t.status,
       t.priority,
       t.requester_email AS email_hash,
       t.requester_phone AS phone_hash
FROM raw.support_tickets t;
