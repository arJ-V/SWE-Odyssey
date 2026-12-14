"""The mediavault SDK for Python: upload originals, follow them through the pipeline, fetch their files,
share them, analyse them, and check webhook deliveries. See sdk/python/README.md."""

from mediavault.client import Client, fetch_shared, open_share
from mediavault.endpoints import Endpoints, discover
from mediavault.errors import ApiError, MediaVaultError, Timeout, TransferError
from mediavault.signatures import verify

__version__ = "1.0.0"
__all__ = ["ApiError", "Client", "Endpoints", "MediaVaultError", "Timeout", "TransferError", "discover",
           "fetch_shared", "open_share", "verify"]
