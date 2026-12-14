# ADR 0011: Four data classes, carried by a tag, enforced on the plan

Status: accepted (2026-08)

## Context

Every service page describes its data in its own words: "personal", "financial", "commercially
confidential", "no customer data". Security reviews asked the same question of every new store (what is
in it, and who can read it), answered it in the review thread, and the answer was gone by the next
change. Two reviews in one quarter approved a topic carrying customer e-mail addresses with no
encryption at rest, because the reviewer of the topic was not the reviewer of the messages.

We wanted the answer to live on the resource, where the gate can read it, and a short list of classes
that maps every service page's words onto a protection.

## Decision

- **Four classes**, in order of sensitivity: `public`, `internal`, `confidential`, `restricted`. What
  each holds, with examples, is the table in `policies/README.md` ("Data classes"); the list itself is
  `policies/lib/classes.rego`. Personal or financial data is at least `confidential`. Reportable data
  (card data, credentials, identity documents) is `restricted`.
- **The class is a tag, `data-class`, on the store.** House modules that take a `data_class` input add
  it to the context's tags and protect the store as its class asks: `modules/topic/v2.1`
  (confidential and restricted topics are encrypted), `modules/param/v2.1` and `modules/ssm-tree/v1.0`
  (confidential and restricted values are SecureString). The input is required, and validated against
  the four names, in each of them.
- **The gate judges the result, not the module.** `DATA-001` (`policies/data_class.rego`) fails a
  `data-class` tag that is not one of the four; `SNS-SSE-001` (`policies/sns.rego`) a confidential or
  restricted topic without a key; `SSM-SEC-001` (`policies/ssm.rego`) a confidential or restricted
  parameter that is not a SecureString; `DATA-002` a restricted store of any kind not on a
  customer-managed key. A store built by any module code is judged exactly like one built by a
  house module.
- **Classify by the most sensitive field a value can carry**, not the usual one. A notification topic
  whose messages usually carry an order id, and sometimes the customer's e-mail address, is
  confidential.
- **A store without the tag is not judged by the class rules.** The tag arrives with the module
  versions that take a class; a store is classed when its caller moves to one. Tables and buckets have
  no class input yet, so their class is stated on their service page until a version of their module
  takes one.
- **Lowering a class is a reviewed change** with the owning team and security, and the service page
  says why. Raising one is an ordinary change.

## Consequences

- A reviewer reads the class in the diff (`data_class = "confidential"`) and the gate checks that the
  protection follows. Security reviews the class, not the encryption settings.
- Moving an existing topic from `topic/v2.0` to `topic/v2.1` is an in-place update (the same address,
  `aws_sns_topic.this`): the tag is added and, for a sensitive class, encryption is turned on. Nothing is
  recreated, so it needs no waiver.
- Service pages keep their own words, and each has a "Data classes" table that maps every store to one
  of the four (`docs/services/`).
- `DATA-002` asks for a customer-managed key because an AWS-managed key's policy cannot be narrowed
  (`policies/README.md`). How a store gets such a key is the store's module's business; this ADR does
  not choose one.

## Alternatives considered

- **A class per service** (in the catalog) instead of per store. Rejected: most services own a mix,
  such as fraud's internal parameters next to its confidential decisions.
- **Encrypting everything with a customer-managed key** and skipping classes. Rejected for now: it
  answers "how" without answering "what is in it", which is the question reviews kept asking.
