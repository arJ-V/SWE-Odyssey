"""Multipart uploads for large files: the service starts and completes the upload, the client
PUTs each part to its own presigned URL and reports the ETag S3 answered with."""

from __future__ import annotations

from botocore.exceptions import ClientError

from common import aws, config, http, storage


def start(asset: dict, parts: int, tenant: dict) -> dict:
    s3 = aws.s3()
    upload_id = s3.create_multipart_upload(
        Bucket=config.INGEST_BUCKET, Key=asset["original_key"], ContentType=asset["content_type"],
        **storage.encryption(tenant))["UploadId"]
    urls = [{"part_number": number,
             "url": s3.generate_presigned_url(
                 "upload_part", ExpiresIn=config.UPLOAD_TTL_SEC,
                 Params={"Bucket": config.INGEST_BUCKET, "Key": asset["original_key"],
                         "UploadId": upload_id, "PartNumber": number})}
            for number in range(1, parts + 1)]
    return {"asset_id": asset["asset_id"], "upload_id": upload_id, "parts": urls,
            "expires_in": config.UPLOAD_TTL_SEC}


def complete(asset: dict, upload_id: str, parts: list[dict]) -> None:
    listing = [{"PartNumber": part["part_number"], "ETag": part["etag"]}
               for part in sorted(parts, key=lambda p: p["part_number"])]
    try:
        aws.s3().complete_multipart_upload(Bucket=config.INGEST_BUCKET, Key=asset["original_key"],
                                           UploadId=upload_id, MultipartUpload={"Parts": listing})
    except ClientError as exc:
        raise http.ApiError(409, "multipart_failed", exc.response["Error"].get("Message", "")) from exc
