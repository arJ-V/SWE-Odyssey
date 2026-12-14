# ADR-0015: The merchant portal's API

Status: accepted (2025-09)

## Decision

- `MerchantAPI` (`ll-portal`) is what the merchant dashboard calls: balances, the pending
  account's transactions, statements. A merchant sees only the merchant accounts its record in
  `merchants` lists (`X-Merchant-Id`).
- The portal reads the ledger and the statement objects; it never writes. What it shows of an
  entry is what the statement shows of it.
- Amounts are minor units, as everywhere in our APIs.

## Consequences

A change to what statements show of an entry is a change to the portal too.
