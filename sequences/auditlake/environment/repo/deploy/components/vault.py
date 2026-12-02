"""The token vault: DynamoDB `token_vault` and its backup copy, and the KMS key for tenant data keys."""

import support

ORDER = 15
TABLE = "token_vault"
BACKUP_TABLE = "token_vault_backup"
KEY_ALIAS = "alias/al-vault"


def deploy() -> None:
    support.ensure_kms_alias(KEY_ALIAS, "auditlake: tenant data keys of the token vault")
    support.ensure_table(TABLE, "pk")
    support.ensure_table(BACKUP_TABLE, "pk")
