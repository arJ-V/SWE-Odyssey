-- Legal: every contract with its current status and whether its terms are on file.
CREATE OR REPLACE VIEW marts.contract_register AS
SELECT c.id AS contract_id, c.customer_id, c.title, c.status, c.value, c.starts_on, c.ends_on,
       c.terms IS NOT NULL AS terms_on_file,
       length(c.terms) AS terms_length,
       (SELECT max(e.at) FROM raw.contract_events e WHERE e.contract_id = c.id) AS last_event_at
FROM raw.contracts c;
