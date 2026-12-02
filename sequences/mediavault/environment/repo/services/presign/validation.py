"""Shape checks for upload API requests. Content checks happen later, in the probe."""

from __future__ import annotations

from common import config, http

MAX_NAME = 255
MAX_PARTS = 100


def upload_request(body: dict) -> dict:
    filename = body.get("filename")
    if not isinstance(filename, str) or not filename.strip() or len(filename) > MAX_NAME or "/" in filename:
        raise http.ApiError(400, "bad_filename", "filename must be 1-255 characters without '/'")
    content_type = body.get("content_type")
    if not isinstance(content_type, str) or "/" not in content_type:
        raise http.ApiError(400, "bad_content_type", "content_type must be a media type such as video/mp4")
    size = body.get("size_bytes")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size <= 0):
        raise http.ApiError(400, "bad_size", "size_bytes must be a positive integer")
    if size is not None and size > config.MAX_ASSET_BYTES:
        raise http.ApiError(413, "too_large", f"assets are limited to {config.MAX_ASSET_BYTES} bytes")
    metadata = body.get("metadata") or {}
    if not isinstance(metadata, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in metadata.items()):
        raise http.ApiError(400, "bad_metadata", "metadata must map strings to strings")
    drill = body.get("drill") or {}
    if not isinstance(drill, dict) or not all(
            isinstance(k, str) and k.startswith("mv-") and isinstance(v, str) for k, v in drill.items()):
        raise http.ApiError(400, "bad_drill", "drill must map mv-* tag names to strings")
    return {"filename": filename, "content_type": content_type, "size_bytes": size, "metadata": metadata,
            "drill": drill}


def part_count(body: dict) -> int:
    parts = body.get("parts")
    if isinstance(parts, bool) or not isinstance(parts, int) or not 1 <= parts <= MAX_PARTS:
        raise http.ApiError(400, "bad_parts", f"parts must be between 1 and {MAX_PARTS}")
    return parts


def completion(body: dict) -> dict:
    upload_id, parts = body.get("upload_id"), body.get("parts")
    if not isinstance(upload_id, str) or not isinstance(parts, list) or not parts:
        raise http.ApiError(400, "bad_request", "upload_id and parts are required")
    for part in parts:
        if not isinstance(part, dict) or not isinstance(part.get("part_number"), int) or not isinstance(part.get("etag"), str):
            raise http.ApiError(400, "bad_request", "each part needs part_number and etag")
    return {"upload_id": upload_id, "parts": parts}
