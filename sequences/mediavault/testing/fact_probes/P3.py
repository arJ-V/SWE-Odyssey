"""P3: S3 may deliver the same notification more than once, and multipart completion has its own event name.

The emulator never duplicates a notification by itself, so the first half cannot be observed here;
the design's fallback applies (graders re-send the notification message). The probe checks the
second half and that exactly one notification arrives per upload.
"""
from _probe import bucket_with_queue, finish, s3_events, support

bucket, queue = bucket_with_queue()
s3 = support.client("s3")
s3.put_object(Bucket=bucket, Key="single.bin", Body=b"x")
upload = s3.create_multipart_upload(Bucket=bucket, Key="multi.bin")["UploadId"]
etag = s3.upload_part(Bucket=bucket, Key="multi.bin", UploadId=upload, PartNumber=1, Body=b"y" * 1024)["ETag"]
s3.complete_multipart_upload(Bucket=bucket, Key="multi.bin", UploadId=upload,
                             MultipartUpload={"Parts": [{"PartNumber": 1, "ETag": etag}]})
events = sorted((r["s3"]["object"]["key"], r["eventName"]) for r in s3_events(queue, 3, timeout=8))
print("events:", events)
finish(events == [("multi.bin", "ObjectCreated:CompleteMultipartUpload"), ("single.bin", "ObjectCreated:Put")],
       f"one event per upload, no spontaneous duplicates; event names {[e[1] for e in events]}")
