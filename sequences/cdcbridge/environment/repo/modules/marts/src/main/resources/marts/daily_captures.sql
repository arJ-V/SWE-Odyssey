-- Finance: card captures per day, reconciled every morning against the processor's settlement
-- file. A capture is a payment's change to 'captured' as the stream received it (hist; raw only
-- holds the latest state, and most captured payments are settled a day or two later). One hist
-- row per change received (ADR 0009); rows read by bootstrap or resync are not changes. Amounts
-- are the payment's as it stands in raw.
CREATE OR REPLACE VIEW marts.daily_captures AS
SELECT CAST(h.captured_at AS DATE) AS captured_on,
       count(*) AS captures,
       sum(p.amount) AS captured_amount
FROM hist.payments_changes h
JOIN raw.payments p ON p.id = h.id
WHERE h.status = 'captured' AND h._cdc_op IN ('i', 'u')
GROUP BY 1;
