# Payments

The payments team produces, from our contracts:

- **`payments.v1`** (`payments.v1-value`): one event per payment status change of an order
  (AUTHORISED, CAPTURED, DECLINED, VOIDED), keyed by order id, six partitions. `sy-payments` lands
  the latest status per payment id.
- **`refunds.v1`** (`refunds.v1-value`): one event per refund, keyed by order id, three
  partitions. A refund is never changed after it is sent; an order can have several refunds,
  including partial refunds of the same amount. `refund_id` identifies a refund. `sy-refunds`
  lands them.

Payments books refunds by the UTC day of `created_at`; finance's export follows that (ADR 0011).
