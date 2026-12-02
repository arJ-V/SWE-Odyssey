"""P4: a KMS key cannot be deleted at once: deletion is scheduled with a waiting period, and its alias
is a separate resource."""
from _probe import *

kms = client("kms")
key = kms.create_key(Description="probe p4")["KeyMetadata"]
alias = f"alias/probe-p4-{TAG}"
kms.create_alias(AliasName=alias, TargetKeyId=key["KeyId"])
notes = []
for days in (1, 6):
    try:
        kms.schedule_key_deletion(KeyId=key["KeyId"], PendingWindowInDays=days)
        fails("P4", f"a {days}-day window was accepted")
    except ClientError as exc:
        notes.append(f"window {days} -> {code(exc)}")
out = kms.schedule_key_deletion(KeyId=key["KeyId"], PendingWindowInDays=7)
state = kms.describe_key(KeyId=key["KeyId"])["KeyMetadata"]
if state["KeyState"] != "PendingDeletion":
    fails("P4", f"state after scheduling: {state['KeyState']}")
notes.append(f"window 7 -> KeyState PendingDeletion, DeletionDate {out.get('DeletionDate')}")
aliases = [a for p in kms.get_paginator("list_aliases").paginate() for a in p["Aliases"] if a["AliasName"] == alias]
notes.append(f"alias still listed after scheduling: {bool(aliases)}")
try:
    kms.encrypt(KeyId=key["KeyId"], Plaintext=b"x")
    notes.append("encrypt with a pending key WORKS")
except ClientError as exc:
    notes.append(f"encrypt with a pending key -> {code(exc)}")
kms.delete_alias(AliasName=alias)
key2 = kms.create_key(Description="probe p4 b")["KeyMetadata"]
kms.create_alias(AliasName=alias, TargetKeyId=key2["KeyId"])
notes.append("alias name reusable for a new key after delete_alias")
kms.cancel_key_deletion(KeyId=key["KeyId"])
notes.append(f"cancel_key_deletion -> {kms.describe_key(KeyId=key['KeyId'])['KeyMetadata']['KeyState']}")
if not aliases:
    fails("P4", "; ".join(notes))
holds("P4", "; ".join(notes))
