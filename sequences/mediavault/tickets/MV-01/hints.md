- Object keys follow one grammar, `tenants/<tenant>/assets/<asset_id>/<kind>/<file>`, and are built
  and parsed only in the shared keys module; the gate rejects key handling anywhere else. The house
  rule is that nothing a client typed is part of a key: the file part is a fixed name, and the
  client's file name is kept as data (object metadata `original-name`, percent-encoded, and
  `original_name` on the catalog record). Today the upload function still puts the file name into
  the key.
- A storage event does not carry the object key itself. The key in it is form-encoded: a space
  arrives as `+`, a real plus sign as `%2B`, non-ASCII characters as percent-encoded UTF-8. It has
  to be decoded with the form decoding (plus becomes space) before the object can be read.
- A multipart upload announces itself with a different event name
  (`ObjectCreated:CompleteMultipartUpload`) than a single PUT (`ObjectCreated:Put`).
- Storage events are delivered at least once. An asset's state may only change through the shared
  `transition()` function, which writes with a condition on the record's `version` and raises a
  conflict when the asset has already moved; a consumer that sees an asset which already left
  `uploaded`, or that loses that race, treats the event as old news. The probe currently rewrites
  the whole record with a plain put instead.
