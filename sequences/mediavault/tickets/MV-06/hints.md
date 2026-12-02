- The platform refuses a presigned link made with the legacy signature version when the signer is
  a function's role: the GET answers 403 before it reaches storage. The signing library's default
  for S3 presigning is that legacy version; only a client configured for Signature Version 4
  produces links that work, and for an encrypted bucket nothing else is valid anyway. The shared
  client in `common/aws.py` is configured that way; the delivery function builds clients of its
  own, per bucket, and only the one for the renditions bucket asks for version 4.
- Everything about a rendition kind is declared in its profile, including the content type it is
  delivered with and (when it is not the renditions bucket) the bucket it is stored in. The
  delivery function still has a hand-written table of content types that predates the profiles.
  Stored objects were written with a generic content type, so the type has to come with the link
  (`response-content-type`), not from the object.
- A duplicate upload is a link: `linked_to` on its record, no files of its own, its upload deleted.
  When the first uploader of shared content is deleted, one link takes over the file attributes
  (`original_key` and the rendition keys) while the objects stay under the first uploader's prefix;
  a restored asset comes back as a link to whoever holds the content. So a file's key must be read
  from the record that holds the files, never rebuilt from the asset's id.
- `mvctl verify` checks role policies: a role that may read objects of the encrypted ingest bucket
  must also be allowed `kms:Decrypt` under the content key's alias.
