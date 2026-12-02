"""The lake bucket: S3 `al-lake`, versioned, encrypted with the KMS key behind alias/al-lake."""

import support

ORDER = 10
BUCKET = "al-lake"
KEY_ALIAS = "alias/al-lake"


def deploy() -> None:
    key_arn = support.ensure_kms_alias(KEY_ALIAS, "auditlake: lake objects")
    support.ensure_bucket(BUCKET, versioned=True, kms_key=key_arn)
