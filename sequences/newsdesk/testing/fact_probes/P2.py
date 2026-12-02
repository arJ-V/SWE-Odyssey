"""P2: PutObject without a content type stores binary/octet-stream."""
from _probe import TAG, client, finish

s3 = client("s3")
bucket = f"probe-p2-{TAG}"
s3.create_bucket(Bucket=bucket)
s3.put_object(Bucket=bucket, Key="world/2026/01/a/index.html", Body=b"<!doctype html><title>x</title>")
plain = s3.head_object(Bucket=bucket, Key="world/2026/01/a/index.html")["ContentType"]
s3.put_object(Bucket=bucket, Key="b.html", Body=b"<p>", ContentType="text/html; charset=utf-8")
typed = s3.head_object(Bucket=bucket, Key="b.html")["ContentType"]
finish("P2", plain == "binary/octet-stream" and typed == "text/html; charset=utf-8",
       f"no ContentType -> {plain!r} (the .html suffix is not used); explicit ContentType kept as {typed!r}")
