# Postmortem 2025-09-22: "we miss you" emails to customers who had just ordered

Status: closed. Severity: 3 (a published feature's meaning not what its readers assumed; customers
emailed wrongly). Author: Growth ML with the feature store.

## What happened

Growth's weekly re-engagement campaign leaves out customers who ordered within the last day, by the
rule `customer_days_since_last_order == 0`. Customer care forwarded replies from customers who had
received the "we miss you" email the morning after an order. The rule had never matched anyone.

Version 1 of the feature counted *calendar days* between the date of the customer's last order event
and the date of the cutoff:

```sql
date_diff('day', CAST(max(event_time) AS DATE), CAST($as_of AS DATE))
```

Cutoffs are at 00:00Z, so every order of the previous UTC day read 1, whether it was placed ten
minutes or twenty-three hours before the cutoff, and 0 could not occur. The campaign's authors had
read the catalog's "days from the customer's last order to the cutoff" as elapsed days. The query
also took the last order *event*, so a customer whose last order was cancelled the next day looked
like a customer who had ordered the next day.

Nothing failed: the values matched the SQL, parity agreed, and the models trained on the feature
had learned its values as they were.

## Why it was there for six months

- The feature was published with the first batch of features (2025-03-03). Its tests used orders at
  noon and checked values against the same SQL, not against a reader's idea of a day.
- The catalog's sentence did not say what a day is or which events count.
- The models that read it did not care: a constant shift of one is absorbed by an intercept. The
  first reader that compared it with a fixed number was the campaign rule.

## What we changed

- Version 2 (published 2025-10-06): whole days of 24 hours from the last `order_placed` event to the
  cutoff, `floor((as_of - max(event_time)) / 24 h)`. An order in the last 24 hours reads 0, and a
  cancellation's own time no longer counts. Its tests include an order ten minutes before a cutoff
  and a cancelled order.
- Version 1 is deprecated and offline only: training sets built with it can be rebuilt, nothing new
  may read it. A change of meaning is a new version, never a fix to the old one (ADR 0001); readers
  moved to version 2 as they chose, the campaign first.
- The catalog says, for every time-based feature, what a day is and which events count, and the
  new-feature runbook asks for a test at the edge of the window.

## What went well

Version 1 stayed what it was, so the churn model trained on it kept getting the inputs it was trained
on until Growth retrained it, and the two versions could be compared side by side for a month.
