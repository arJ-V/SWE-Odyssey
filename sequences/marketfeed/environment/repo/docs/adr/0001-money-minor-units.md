# ADR 0001: money is integer minor units

**Status:** accepted

**Decision.** Inside the system an amount is an integer number of minor units (cents). That holds
for table items, cache items, API answers and events. Decimal text ("19.99") exists only where
people or other systems hand us a price: the `price` field of `PUT /prices/{sku}` and the `price`
column of an import file. It is converted once, on the way in, by `common/money.py`.

**Why.** Binary floating point cannot hold most decimal prices exactly, and a sum or a percentage
computed on such values drifts by a minor unit often enough to show up in reconciliation. The
DynamoDB resource API takes the same view: it refuses Python floats outright and stores numbers
as `Decimal`. Integers are exact, compare exactly and survive every hop unchanged.

**Consequences.**
- Decimal text is parsed with `decimal.Decimal`, never with `float`. `money.parse_decimal`
  accepts plain decimals only (digits, optionally a point and more digits).
- Input with more decimal places than the currency has is rounded half to even
  (`docs/pricing-precedence.md`).
- Amounts read from DynamoDB arrive as `Decimal`; convert with `int()` before arithmetic or JSON.
