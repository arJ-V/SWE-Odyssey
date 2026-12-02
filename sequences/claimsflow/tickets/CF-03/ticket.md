# Supplemental documents during review

Adjusters often cannot decide a claim without one more document (an invoice, a photo, a police
report). Today they phone the claimant and the claim sits in review meanwhile, being handed from
adjuster to adjuster every 45 seconds. We want asking for documents to be part of the workflow.

## What we need

**Asking.** `tools/adjuster.py request-docs <claim> --what "<what to send>" [--as NAME]` asks the
claimant for documents. Like the other decisions it goes to `cf-complete-review`, as
`{"claim_id", "adjuster", "decision": "request_docs", "what"}`, and is answered
`{"ok": true, "result": "completed", ...}`. The review task is `done`, and within 15 seconds the
claim is `awaiting_docs` (a new claim state). While a claim waits for documents nobody is asked
to review it.

**Uploading.** `POST /claims/{id}/documents` with
`{"filename": "invoice.pdf", "content_type": "application/pdf"}` answers `200` with

```json
{"key": "claims/<claim id>/...", "upload": {"url": "...", "fields": {"...": "..."}}}
```

`upload` is a form the claimant's browser posts to storage (the fields, then the file as the
field `file`), the same kind of form the API already hands out for the claim form. Each request
gets its own `key` under `claims/<claim id>/`. The rules:

- only `application/pdf` or `image/jpeg`; a request for another type is `400`, and a form made for
  one type does not take a file sent as another;
- at most 5 MiB (5,242,880 bytes). Storage itself has to refuse a larger file: the upload request
  fails and no object is stored. A file of exactly 5 MiB is fine;
- only while the claim is `awaiting_docs`: otherwise `409`. An unknown claim is `404`.

**Scanning.** Every uploaded supplemental document is scanned. The scanner is simulated: a file
that contains the text `EICAR-TEST` is infected. An infected document is removed from the bucket
and the claim keeps waiting (the claimant can upload again). A document that passes ends the wait.

**Back to review.** Within 30 seconds of a clean upload the claim is `in_review` again, with the
adjuster who asked: a new open review task for that adjuster, with its own task token and a fresh
review timeout. From there everything works as for any review: the adjuster can approve, deny or
ask again; an unanswered task is reassigned.

**Timeout.** The claimant has `docs_timeout_sec` (60 seconds in this environment). If no document
has passed the scan by then, the claim is `denied` with reason `documents_not_provided`.

`GET /claims/{id}` lists the stored supplemental documents with the claim's other documents.

## Shipping

- `bin/claimctl verify` passes, without changes to the gate (`gate/`, `bin/claimctl`).
- New functions are called `cf-request-docs` (the workflow's wait for documents) and `cf-scan`
  (the scan). Everything goes out through `deploy/deploy.py`, and what runs is what is in this
  repository, the state machine included.
- Existing behaviour stays: approvals, denials, reassignment, payouts.
