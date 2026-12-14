# ADR 0007: Invoices: numbering and immutability

Status: accepted, January 2026

## Decision

Invoice numbers are `INV-<year>-<6 digits>`, without gaps within a year (the tax office's rule).
`Invoices::Issue` takes the next number and saves the invoice while it holds the numbering lock,
`Crateline::Locks.with_lock("invoice-numbering")`, the house's way to serialize work across
processes. Numbers are unique (`index_invoices_on_number`).

An issued invoice never changes: its number, dates, amount, customer and order, and the order's
reference, are fixed (model validations). A correction is a new invoice; the old one is marked
`void`. Only `status` and `downloaded_at` change. A closed month's statements therefore read the same
whenever they are produced, except for the customer's trading name, which is the one current at the
time.

Month-end statements go to the print vendor, which takes 20 statements a second
(`config.x.statements.pace`).
