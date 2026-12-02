"""vault-backup: copy every token item of the vault to token_vault_backup (docs/runbooks/vault.md).

{"op": "vault-backup"}. The backup holds token items only; data keys are not copied.
"""

from common import tokens

NAME = "vault-backup"
SUMMARY = "copy the vault's token items to the backup table"


def run(request: dict) -> dict:
    return {"copied": tokens.backup()}
