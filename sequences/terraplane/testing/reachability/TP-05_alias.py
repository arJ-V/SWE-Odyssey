"""TP-05, L1: alias/tp-staging-data already exists, left by a 2026-10 spike, and points at prod's data key.
Shown by KMS."""
from _probe import aws, done

seen = []
staging = aws("kms", "describe-key", "--key-id", "alias/tp-staging-data", check=False)
prod = aws("kms", "describe-key", "--key-id", "alias/tp-prod-data")["KeyMetadata"]["KeyId"]
target = staging.get("KeyMetadata", {}).get("KeyId") if isinstance(staging, dict) else None
seen.append(f"alias/tp-staging-data -> {target}; alias/tp-prod-data -> {prod}")
done("TP-05 staging's alias is taken and names prod's key", target == prod, seen)
