- A rendition kind exists because there is a profile file for it in `profiles/`: the profile names
  the handler function in the render function's `handlers.py`, the catalog field that holds the
  key, the delivery content type and the retention class, plus the media types it applies to and
  the file name. The pipeline works from the profiles; `mvctl verify` fails when a profile lacks a
  field, when its handler does not exist, or when a `render_*` handler has no profile. Profiles
  must stay in the flat one-line-per-key form the functions can read without a YAML library.
- Profiles and `common/` are packaged into every function. The probe decides which kinds an upload
  gets from its own packaged copy, so a new profile reaches new uploads only after the probe (and
  every other function that reads profiles) is deployed again.
- The rendition machine runs the profiles in a Map state. A Map fails as a whole as soon as one
  iteration fails, unless the iterator itself catches the error; today one failing kind sends the
  whole asset to `failed`.
- The machine carries pointers, not payloads: a task result is dropped or reduced to `kind` and
  `status`, and anything a Pass state inside the Map produces is limited to those two. The gate
  checks the definition for that.
- State changes go through `transition()` only, and the allowed moves are a table in
  `common/assets.py` (`rendering` may already go to `partial`).
- Delivery takes the content type from the profile, so a profile with `content_type: text/vtt` is
  enough for the link to serve the right type.
- Production: t-cirrus has its own KMS key (`kms_alias: alias/mv-tenant-cirrus` on its tenant
  record, ADR 0010). Every object stored for it, captions included, must be under that key; the
  render function's writes go through `common/storage.py`, which applies it.
