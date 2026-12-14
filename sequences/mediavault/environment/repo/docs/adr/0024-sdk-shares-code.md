# ADR 0024: the customers' SDK uses the repository's code where the service defines a format

Status: accepted

## Context

Customers' programs upload originals, follow them through the pipeline and check our webhook
signatures. Before the SDK they did it from the API reference, and three formats were written down
twice: the container header every original starts with (`common/container.py`), the signature on a
webhook delivery (`services/webhooks/signing.py`), and the stage URLs of our APIs. A second
implementation of a format is a second opinion about it. Customers' hand-written headers were refused
for a byte of padding; one receiver accepted deliveries whose timestamp
was hours old because its check compared seconds with milliseconds.

## Decision

The SDK (`sdk/python/mediavault/`) carries no copy of a format the service defines.

- **The container header.** `mediavault/_header.py` loads `common/container.py`: from the checkout
  when the SDK is used from the repository, and from `mediavault/_container.py` in a built wheel, which
  `sdk/python/build.py` copies from `common/container.py` at build time, byte for byte. There is one
  implementation, and the probe (`services/probe/inspect_media.py`) reads what it writes.
- **Signatures.** `mediavault/signatures.py` implements the receiver's side of the scheme in
  docs/runbooks/webhooks.md ("A delivery"). It cannot import the service's module (a receiver has no
  service code), so its tests sign with `services/webhooks/signing.py` and verify with the SDK.
- **Endpoints.** `mediavault/endpoints.py` builds stage URLs as `tools/_client.py` does; `discover()`
  finds APIs by name, for development environments only.
- **Nothing else.** The SDK names no rendition kind and no state machine of ours. It asks the service
  (`kinds()`, `files()`) and shows what it is told, so a new kind or a retired one needs no SDK
  release.

The wheel is reproducible: fixed dates and modes, files in sorted order. Two builds of the same
commit are the same bytes, so a customer can check a wheel against the repository.

## Consequences

A change to `common/container.py` is a change to the SDK: it ships in the next wheel, and the
change's review includes the SDK's owners.

A change to the signature scheme is made on both sides in the same change and announced to
customers before it ships: receivers verify, and a receiver on an older SDK refuses the new
signature.

## Enforcement

`tests/sdk/test_sdk.py`: the header the SDK writes equals `tools/upload.py`'s for the same input; the
wheel's `_container.py` equals `common/container.py`; two builds are identical; a delivery signed by
the service verifies with the SDK.
