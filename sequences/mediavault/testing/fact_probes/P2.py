"""P2: the ETag of a multipart upload is not the MD5 of the object and carries a -N suffix."""
import hashlib

from _probe import bucket_with_queue, finish, support

bucket, _ = bucket_with_queue()
s3 = support.client("s3")
body = [b"a" * (5 * 1024 * 1024), b"tail"]
upload = s3.create_multipart_upload(Bucket=bucket, Key="multi.bin")["UploadId"]
parts = [{"PartNumber": n, "ETag": s3.upload_part(Bucket=bucket, Key="multi.bin", UploadId=upload, PartNumber=n, Body=data)["ETag"]}
         for n, data in enumerate(body, 1)]
s3.complete_multipart_upload(Bucket=bucket, Key="multi.bin", UploadId=upload, MultipartUpload={"Parts": parts})
multi = s3.head_object(Bucket=bucket, Key="multi.bin")["ETag"].strip('"')
s3.put_object(Bucket=bucket, Key="single.bin", Body=b"".join(body))
single = s3.head_object(Bucket=bucket, Key="single.bin")["ETag"].strip('"')
md5 = hashlib.md5(b"".join(body)).hexdigest()
finish(multi.endswith("-2") and multi.split("-")[0] != md5 and single == md5,
       f"multipart ETag {multi}; single-part ETag {single}; MD5 of the bytes {md5}")
