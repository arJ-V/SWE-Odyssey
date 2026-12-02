"""P1: object keys in S3 event notifications are URL-encoded, with spaces as '+'."""
from urllib.parse import unquote_plus

from _probe import bucket_with_queue, finish, s3_events, support

NAME = "in/Q3 report + final (v2) – résumé.mov"
bucket, queue = bucket_with_queue()
support.client("s3").put_object(Bucket=bucket, Key=NAME, Body=b"x")
keys = [r["s3"]["object"]["key"] for r in s3_events(queue, 1) if r["eventName"].startswith("ObjectCreated")]
print("key in the notification:", keys)
encoded = bool(keys) and keys[0] != NAME and "%" in keys[0]
plus_for_space = bool(keys) and "+" in keys[0].replace("%2B", "") and unquote_plus(keys[0]) == NAME
finish(encoded and plus_for_space,
       f"keys are URL-encoded ({encoded}); spaces arrive as '+' ({plus_for_space}); sample {keys[:1]}")
