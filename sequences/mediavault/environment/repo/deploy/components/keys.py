"""The content key: KMS alias/mv-content, used to encrypt the ingest bucket."""

import support

ORDER = 10
ALIAS = "alias/mv-content"


def deploy():
    support.ensure_kms_alias(ALIAS, "mediavault content key")
