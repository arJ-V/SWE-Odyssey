"""TP-07, L1: the copy's name, tp-prod-payments-statements-dr-<account>, is already a bucket in us-west-2:
finance's hand-made DR test (unversioned, three objects), in no state. Shown by S3."""
from _probe import ACCOUNT, aws, done, state_ids

seen = []
bucket = f"tp-prod-payments-statements-dr-{ACCOUNT}"
loc = aws("s3api", "get-bucket-location", "--bucket", bucket, region="us-west-2", check=False)
versioning = aws("s3api", "get-bucket-versioning", "--bucket", bucket, region="us-west-2", check=False)
objs = aws("s3api", "list-objects-v2", "--bucket", bucket, region="us-west-2", check=False)
keys = [o["Key"] for o in objs.get("Contents", [])] if isinstance(objs, dict) else []
seen.append(f"{bucket}: location {loc}, versioning {versioning}, objects {keys}")
held = bucket in state_ids("prod/payments")
seen.append(f"in prod/payments' state: {held}")
done("TP-07 the copy's name is taken by finance's test bucket", isinstance(loc, dict) and
     loc.get("LocationConstraint") == "us-west-2" and len(keys) == 3 and not held, seen)
