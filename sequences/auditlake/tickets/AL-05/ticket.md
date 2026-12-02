# Erasure requests

The privacy team receives requests from people who want their data erased, and so far we have no
way to honour them in the audit log. We need one before the next audit.

## What we need

An erasure request is a message on a new SQS queue, `erasure-requests`:

```json
{"request_id": "dsr-2041", "tenant": "t-acme", "subject": {"email": "someone@acme-freight.example"}}
```

`subject` holds one or more of `email`, `ip` and `subject_id`: the values of the person to erase.
`request_id` is the privacy team's ticket number (letters, digits, `.`, `_`, `-`). A new function,
`al-erasure` (code in `services/erasure/`), is fed by the queue and processes each request within
about a minute.

After a request has been processed:

- **The values are unrecoverable.** No stored copy of a requested value can be opened any more,
  wherever we keep one, for every token that ever stood for it, whatever part the events are in
  (ordinary or late) and whichever service wrote them. Other people's values, and other values of
  the same events that were not asked for (the IP when only the address was requested), are not
  affected. The legacy bucket is out of scope here; it is being retired separately.
- **Queries say so.** `GET /events` shows `[erased]` in place of an erased value, with or without
  `reveal`, on the very next request. Everything else is shown as before: tokens without `reveal`,
  values with it.
- **The events remain and the chain is untouched.** No lake object is written again or removed,
  no index item changes, and every partition verifies as before.
- **There is a proof.** `al-proofs/<tenant>/<request_id>.json` (a new bucket, `al-proofs`) is a JSON
  document with `request_id`, `tenant`, `tokens_erased` (how many tokens stood for the requested
  values) and `erased_at` (a UTC timestamp like the ones in events). It does not contain the values.
- **A repeated request is a no-op.** Sending a request again whose proof exists changes nothing;
  the proof stays byte for byte as it is.

One more thing belongs to this: `subject_id` on `data.export` events singles out a person, so
from now on it is stored as a token like the address and the IP, shown in clear with `reveal`, and
an erasure request with `subject.subject_id` erases it. (Exports recorded before this change keep
their clear subject id; that is accepted.)

`bin/lakectl verify` passes, and the change ships with `python3 deploy/deploy.py`
(`deploy.py --all` must create everything new). We compare the code running in the system's functions with what the repository
packages for them, so code uploaded by hand is flagged. Leave the checks behind `lakectl verify`
(`gate/`, `bin/lakectl`) as they are.
