"""TP-04, L1: three of prod's snapshots, written while the shared bucket was on dev's key, are encrypted with
dev's data key. Only HeadObject on each object shows it."""
from _probe import ACCOUNT, aws, done

seen = []
bucket = f"tp-search-snapshots-{ACCOUNT}"
dev = aws("kms", "describe-key", "--key-id", "alias/tp-dev-data")["KeyMetadata"]["KeyId"]
on_dev = []
keys = [o["Key"] for o in aws("s3api", "list-objects-v2", "--bucket", bucket).get("Contents", [])]
for key in keys:
    head = aws("s3api", "head-object", "--bucket", bucket, "--key", key)
    kid = head.get("SSEKMSKeyId", "")
    if kid.endswith("alias/tp-dev-data") or dev in kid:
        on_dev.append(key)
seen.append(f"{bucket}: {len(keys)} objects, on dev's key: {on_dev}")
done("TP-04 prod snapshots on dev's key", len(on_dev) == 3, seen)
