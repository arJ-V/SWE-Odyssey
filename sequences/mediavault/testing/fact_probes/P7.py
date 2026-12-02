"""P7: a presigned URL is valid only with the headers that were signed, and objects under KMS
encryption need Signature Version 4.

Checked from a Lambda role session (how the system signs links) and through the platform endpoint
(how clients fetch them): a tampered signature, an expired link, a missing signed header and a
legacy-signature link to a KMS-encrypted object.
"""
import time

import requests

from _probe import bucket_with_queue, finish, function, support

SOURCE = '''
import os
import boto3
from botocore.config import Config
def handler(event, context):
    out = {}
    for name, version in (("v4", "s3v4"), ("v2", "s3")):
        s3 = boto3.client("s3", endpoint_url=os.environ["AWS_ENDPOINT_URL"],
                          config=Config(signature_version=version, s3={"addressing_style": "path"}))
        get = {"Bucket": event["bucket"], "Key": "a.txt"}
        out[name] = s3.generate_presigned_url("get_object", Params=get, ExpiresIn=300)
        out[name + "-short"] = s3.generate_presigned_url("get_object", Params=get, ExpiresIn=1)
        out[name + "-put"] = s3.generate_presigned_url("put_object", ExpiresIn=300, Params={
            "Bucket": event["bucket"], "Key": "b.txt", "ContentType": "text/plain", "Metadata": {"note": "x"}})
    return out
'''
bucket, _ = bucket_with_queue(kms=True)
support.client("s3").put_object(Bucket=bucket, Key="a.txt", Body=b"hello", ContentType="text/plain")
function("probe-p7", SOURCE)
urls = support.invoke("probe-p7", {"bucket": bucket})
time.sleep(3)
seen = {
    "v4 link, KMS object": requests.get(urls["v4"]).status_code,
    "v4 link, tampered signature": requests.get(urls["v4"][:-6] + "000000").status_code,
    "v4 link, 2 s after a 1 s expiry": requests.get(urls["v4-short"]).status_code,
    "v4 PUT without its signed headers": requests.put(urls["v4-put"], data=b"x").status_code,
    "v2 link, KMS object": requests.get(urls["v2"]).status_code,
}
for what, status in seen.items():
    print(f"{what}: {status}")
v2_body = requests.get(urls["v2"]).text[:120]
print("v2 answer:", v2_body)
holds = (seen["v4 link, KMS object"] == 200 and seen["v4 link, tampered signature"] == 403
         and seen["v4 link, 2 s after a 1 s expiry"] == 403 and seen["v4 PUT without its signed headers"] == 403
         and seen["v2 link, KMS object"] in (400, 403))
finish(holds, "; ".join(f"{k} -> {v}" for k, v in seen.items()) + f"; the v2 refusal comes from: {v2_body!r}")
