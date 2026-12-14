"""Reading what an analysis needs from an asset's original: its container header and a sample of the
media after it.

Media in this environment is simulated: an original is a container header (common/container.py)
followed by a payload, and analysis treats the payload as the media's signal spread evenly over the
duration the header states. Only the first SAMPLE_BYTES of the payload are read: an analysis looks
at a fixed amount of signal however large the original is, so its cost does not grow with the
library's largest files.

The original is the one the asset's record names (`original_key`), read from the ingest bucket in
one ranged GET. Nothing here writes the record or asks the probe anything: what the probe recorded
stays as it is, and an asset is never inspected again because it was analysed.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from common import aws, config, container

# Bytes of payload read after the header.
SAMPLE_BYTES = 1024 * 1024


class Unavailable(Exception):
    """The original cannot be analysed. `code` is the API's error code; the message says why."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class Sample:
    """An original's header and the start of its payload."""

    def __init__(self, header: dict, payload: bytes, size: int):
        self.media_type = header["media_type"]
        self.duration_ms = header.get("duration_ms")
        self.width, self.height = header.get("width"), header.get("height")
        self.payload = payload
        self.size = size

    def media(self) -> dict:
        found = {"media_type": self.media_type}
        if self.duration_ms is not None:
            found["duration_ms"] = self.duration_ms
        if self.width and self.height:
            found["frame_width"], found["frame_height"] = self.width, self.height
        return found


def fingerprint(record: dict) -> str | None:
    """What identifies the original a record names: its SHA-256 when recorded, else its key."""
    if record.get("sha256"):
        return "sha256:" + record["sha256"]
    if record.get("original_key"):
        return "key:" + record["original_key"]
    return None


def read(record: dict, sample_bytes: int = SAMPLE_BYTES) -> Sample:
    """The header and payload sample of the record's original. Raises Unavailable."""
    key = record.get("original_key")
    if not key:
        raise Unavailable("no_original", "the asset's record names no original")
    try:
        answer = aws.s3().get_object(Bucket=config.INGEST_BUCKET, Key=key,
                                     Range=f"bytes=0-{container.SIZE + sample_bytes - 1}")
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        raise Unavailable("original_unreadable", f"the original could not be read ({code or 'error'})") from exc
    data = answer["Body"].read()
    total = _total_size(answer.get("ContentRange"), len(data))
    try:
        header = container.parse(data)
    except container.UnsupportedContainer as exc:
        raise Unavailable("unsupported_container",
                          "the original does not start with a container header this system reads") from exc
    if header["media_type"] != record.get("media_type"):
        raise Unavailable("unsupported_container",
                          f"the container says {header['media_type']}, the asset is {record.get('media_type')}")
    return Sample(header, data[container.SIZE:], total)


def _total_size(content_range: str | None, read_bytes: int) -> int:
    """The object's size from a `bytes a-b/total` answer; what was read when there is none."""
    if content_range and "/" in content_range:
        total = content_range.rsplit("/", 1)[1]
        if total.isdigit():
            return int(total)
    return read_bytes
