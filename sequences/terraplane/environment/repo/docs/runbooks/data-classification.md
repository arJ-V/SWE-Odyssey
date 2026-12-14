# Runbook: classifying data

Last reviewed: 2026-09

Why we class stores and what each class asks: ADR 0011. The table of classes, with examples and the rules
that enforce each: `policies/README.md`, "Data classes". This runbook is the rules for choosing a class
and for changing one.

## Rules

1. **Class by the most sensitive value the store can hold**, not the usual one. If one message in a
   thousand can carry an e-mail address, the topic is confidential. If a parameter tree holds a table name
   and a model threshold, it is internal; if it also holds a signing key's id, the id is still internal
   (an id is not a secret), and the key itself is not in a parameter of this repository (ADR 0019).
2. **Personal or financial data is at least confidential.** Account ids that identify a customer,
   e-mail addresses, orders, amounts, risk decisions.
3. **Restricted is for what a leak would make us report**: card data, credentials, identity documents.
   A restricted store is on a customer-managed key (`DATA-002`); a store that needs restricted data
   needs security's review before its first plan.
4. **Internal is operational data with no customer in it**: resource names, counts, ids of our own
   objects, versions, release markers.
5. **Public is what is published anyway**: catalog data shown on the site, documentation.
6. **When in doubt between two classes, take the higher.** Lowering a class later is a reviewed change
   (rule 9); raising one late means data was under-protected meanwhile.
7. **The class goes on the store through its module.** Modules that take `data_class` (`topic/v2.1`,
   `param/v2.1`, `ssm-tree/v1.0`) tag and protect it. A store whose module takes no class yet has its class
   on its service page, in the "Data classes" table, and gets the tag when its caller moves to a version
   that takes one.
8. **One tree, one class.** An `ssm-tree/v1.0` tree's values share a class; values of different classes
   are different trees, or a confidential value is readable as plain text by every reader of the tree.
9. **Lowering a class is reviewed by the owning team and team-security**, and the service page says
   why in the same change (ADR 0011). Raising one is an ordinary change.
10. **A copy keeps the class of its source.** A queue subscribed to a confidential topic, a bucket a job
    exports a confidential table into, a parameter holding a confidential value: each is at least the
    source's class.
11. **Service pages keep their own words.** "Personal", "financial", "commercially confidential" are fine
    in prose; the "Data classes" table maps each store onto one of the four.

## What changes when a store is classed

- A topic moved to `topic/v2.1` with a confidential or restricted class is encrypted, an in-place update
  of the same topic (ADR 0011). Publishers that are AWS services need the module's `publishers` input
  and a customer-managed key; an AWS-managed key's policy cannot admit them (`modules/topic/v2.1/README.md`).
- A parameter moved to `param/v2.1` or into a tree with a sensitive class becomes a SecureString. Readers
  that decrypt with a customer-managed key need `kms:Decrypt` on it; on `alias/aws/ssm` they need nothing
  more than the parameter grant.
- The gate judges the result on every plan that creates or updates the store (`DATA-001`, `DATA-002`,
  `SNS-SSE-001`, `SSM-SEC-001`).

## Refused in review

- A class chosen for the protection it avoids ("internal, so we don't need a key").
- A confidential value in an internal tree.
- A class lowered without security's review, or without a reason on the service page.
