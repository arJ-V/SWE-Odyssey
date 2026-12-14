"""What the portal tells a customer about an asset that failed.

The record's `failure_reason` is a code (docs/data-model.md). The portal shows the code as it is and,
beside it, a sentence a person can act on. A code without a sentence here is still shown, with a
general sentence: a new reason must never turn a failed asset into an error page, and the code
stays the thing clients branch on.
"""

from __future__ import annotations

MESSAGES = {
    "unsupported_type": "This kind of file is not accepted. Upload video, image or audio.",
    "unsupported_container": "The file does not start with a container header this service reads. "
                             "Upload it again with a current client or SDK.",
    "empty": "The upload arrived empty. Upload the file again.",
    "too_large": "The file is larger than the service accepts.",
    "render_failed": "The file was accepted but its renditions could not be made. "
                     "Contact support with the asset id.",
}

GENERAL = "The upload could not be processed. Contact support with the asset id."


def describe(record: dict) -> dict | None:
    """`{"reason", "message"}` for a failed asset; None for any other."""
    if record.get("state") != "failed":
        return None
    reason = record.get("failure_reason") or "unknown"
    return {"reason": reason, "message": MESSAGES.get(reason, GENERAL)}
