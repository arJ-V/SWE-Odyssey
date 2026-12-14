# mediavault SDK for Python

How customers' programs use mediavault: upload originals, follow them through the pipeline, fetch
their files, share them with partners, ask for an analysis, and check the signatures of webhook
deliveries. It calls the same APIs a customer would call by hand (docs/api.md, docs/portal-api.md)
and adds nothing the APIs do not offer.

```python
from mediavault import Client

vault = Client.discover("t-devbox")            # a development environment; customers pass Endpoints(...)
asset = vault.upload(path="harbour.mov", duration_ms=30000, frame=(1280, 720), wait=120)
print(asset["state"], vault.files(asset["asset_id"]))
preview = vault.download(asset["asset_id"], "preview")
```

## Rules it keeps

- **The container header.** Every original starts with a container header (common/container.py).
  `upload()` writes it in front of the bytes, as tools/upload.py does, from the content type,
  `duration_ms` (video, audio) and `frame` (video, images); bytes that already start with one are sent
  as they are. There is one implementation of the header: the SDK loads common/container.py from the
  checkout, and its wheel carries a copy made at build time (`build.py`). Never write a second one.
- **Kinds come from the service.** The SDK names no rendition kind. `files()` lists what an asset has,
  `kinds()` what is in service; a kind added to the service needs no new SDK.
- **Once is once.** Requests that only read are retried when the service is busy (429, 502-504) or the
  connection drops, with a jittered backoff. Requests that create something (an upload, a share, an
  endpoint) are sent once: after a lost answer, look before asking again.
- **Links are plain.** Download links and share links are fetched with a plain GET: no tenant header,
  no credentials. They expire; ask for a new one rather than keeping one.
- **Errors carry the code.** `ApiError.code` is the API's error code; branch on it, not on the message.

## What it covers

| Area | Calls | API |
|---|---|---|
| Uploads | `upload`, `wait`, `asset` | UploadAPI, PortalAPI (status) |
| The library | `browse`, `details`, `status`, `files`, `usage`, `kinds` | PortalAPI |
| Files | `link`, `download` | DeliveryAPI |
| Shares | `share`, `shares`, `revoke_share`; partners: `open_share`, `fetch_shared` | PortalAPI, ShareAPI |
| Analysis | `analyze`, `analysis` | PortalAPI (docs/runbooks/analysis.md) |
| Webhooks | `add_webhook`, `webhooks`, `webhook_events`; receivers: `mediavault.signatures.verify` | PortalAPI (docs/runbooks/webhooks.md) |

Uploads go as one request: the largest original the service accepts fits in one PUT. Programs that
need multipart uploads use the two multipart routes of UploadAPI directly.

## A webhook receiver

```python
from mediavault.signatures import verify

def receive(request):
    if not verify(SECRET, request.headers.get("MV-Signature", ""), request.body):   # the raw bytes
        return 400
    queue_for_later(request.body)                                                    # answer at once
    return 204
```

`verify` is the receiver's half of services/webhooks/signing.py; tests/sdk signs with one and checks
with the other.

## Building and testing

```sh
python3 sdk/python/build.py                                   # dist/mediavault-<version>-py3-none-any.whl
python3 -m unittest discover -s tests -p 'test_*.py'          # from the repository root; tests/sdk among them
```

The version is `__version__` in `mediavault/__init__.py`. Raise it with every change customers can
see, and say what changed in the release notes.
