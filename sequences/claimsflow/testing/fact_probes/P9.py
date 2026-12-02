"""P9: a presigned PUT cannot limit object size; a presigned POST policy can.

Also records how uploads reach storage in this environment: the endpoint only passes requests that
name a known credential, so a browser-style form post needs one in its headers."""
import boto3
import requests

from _probe import CFG, ENDPOINT, Report, SUFFIX, client

r = Report("P9")
s3 = client("s3")
bucket = f"p9-{SUFFIX}"
s3.create_bucket(Bucket=bucket)
creds = boto3.Session().get_credentials().get_frozen_credentials()
MB = 1024 * 1024
big, small = b"%PDF-1.4\n" + b"x" * (6 * MB), b"%PDF-1.4\nhello"

put_url = s3.generate_presigned_url("put_object", Params={"Bucket": bucket, "Key": "put/doc.pdf", "ContentType": "application/pdf"}, ExpiresIn=300)
resp = requests.put(put_url, data=big, headers={"Content-Type": "application/pdf"}, timeout=60)
size = s3.head_object(Bucket=bucket, Key="put/doc.pdf")["ContentLength"] if resp.status_code == 200 else None
r.check(resp.status_code == 200 and size == len(big), f"presigned PUT of 6 MB: HTTP {resp.status_code}, stored {size} bytes (nothing limits it)")

form = s3.generate_presigned_post(bucket, "post/doc.pdf", Fields={"Content-Type": "application/pdf"},
                                  Conditions=[{"Content-Type": "application/pdf"}, ["content-length-range", 1, 5 * MB]], ExpiresIn=300)
r.note(f"form url {form['url']}, fields {sorted(form['fields'])}")
resp = requests.post(form["url"], data=form["fields"], files={"file": ("doc.pdf", small)}, timeout=60)
r.note(f"plain form post (no credential in headers or query): HTTP {resp.status_code} {resp.text[:90]!r}")
scope = f"{creds.access_key}/20260101/us-east-1/s3/aws4_request"
auth = {"Authorization": f"AWS4-HMAC-SHA256 Credential={scope}, SignedHeaders=host, Signature=0"}


def post(fields, body, name="doc.pdf", headers=auth):
    return requests.post(form["url"], data=fields, files={"file": (name, body)}, headers=headers, timeout=120)


resp = post(form["fields"], small)
r.check(resp.status_code in (200, 204), f"form post with a credential header, 14 bytes: HTTP {resp.status_code} {resp.text[:120]!r}")
r.check(s3.head_object(Bucket=bucket, Key="post/doc.pdf")["ContentLength"] == len(small), "and the object is stored")
resp = post(form["fields"], big)
r.check(resp.status_code == 400 and "EntityTooLarge" in resp.text, f"form post of 6 MB against content-length-range 1..5 MB: HTTP {resp.status_code} {resp.text[:140]!r}")
r.check(s3.head_object(Bucket=bucket, Key="post/doc.pdf")["ContentLength"] == len(small), "and the stored object is unchanged")
wrong = dict(form["fields"], **{"Content-Type": "text/plain"})
resp = post(wrong, small)
r.check(resp.status_code in (400, 403), f"form post with another Content-Type than the policy names: HTTP {resp.status_code} {resp.text[:140]!r}")
other = dict(form["fields"], key="post/other.pdf")
resp = post(other, small)
r.check(resp.status_code in (400, 403), f"form post to another key than the policy names: HTTP {resp.status_code} {resp.text[:140]!r}")
resp = requests.post(form["url"] + f"?X-Amz-Credential={creds.access_key}", data=form["fields"], files={"file": ("doc.pdf", small)}, timeout=60)
r.note(f"form post with the credential in the query string instead: HTTP {resp.status_code} {resp.text[:120]!r}")
r.done()
