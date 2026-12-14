"""The container header every original starts with.

There is one implementation of the header, common/container.py, shared by the probe that reads it
and every client that writes it (tools/upload.py, this SDK). The SDK does not keep a copy of its own:
a wheel built by sdk/python/build.py carries the module as `mediavault/_container.py`, and an SDK used
from a checkout of the repository loads common/container.py itself. A header written by the SDK is
therefore byte for byte the one the probe expects.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

# sdk/python/mediavault/_header.py -> the repository's root
_CHECKOUT = Path(__file__).resolve().parents[3] / "common" / "container.py"


def _load():
    try:
        from mediavault import _container  # a built wheel
        return _container
    except ImportError:
        pass
    if not _CHECKOUT.is_file():
        raise ImportError("the container module is missing: build the SDK with sdk/python/build.py, "
                          "or use it from a checkout of the repository")
    spec = importlib.util.spec_from_file_location("mediavault._container_from_checkout", _CHECKOUT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


container = _load()
MAGIC = container.MAGIC
SIZE = container.SIZE


def media_type_of(content_type: str) -> str | None:
    """The media type a content type names, when it is one the header can state."""
    major = (content_type or "").split("/", 1)[0].strip().lower()
    return major if major in container.CODES else None


def with_header(data: bytes, content_type: str, *, duration_ms: int | None = None,
                frame: tuple[int, int] | None = None) -> bytes:
    """`data` with a container header in front, unless it starts with one already.

    Video and audio need `duration_ms`; video and images need `frame` (width, height). Content that is
    not media is returned as it is: the service refuses it either way, and says why.
    """
    if data[:len(MAGIC)] == MAGIC:
        return data
    media = media_type_of(content_type)
    if media is None:
        return data
    if media in ("video", "audio") and not duration_ms:
        raise ValueError(f"{media} needs duration_ms for its container header")
    if media in ("video", "image") and not frame:
        raise ValueError(f"{media} needs frame=(width, height) for its container header")
    width, height = frame if media != "audio" else (0, 0)
    return container.header(media, duration_ms if media != "image" else 0, width, height) + data


def read(data: bytes) -> dict:
    """What a header says (`media_type`, `duration_ms`, `width`, `height`); ValueError if there is none."""
    return container.parse(data)
