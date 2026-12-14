"""The client: everything a customer's program does with its library, as one tenant.

    from mediavault import Client
    vault = Client.discover("t-example")                 # or Client("t-example", Endpoints(...))
    asset = vault.upload(path="harbour.mov", duration_ms=30000, frame=(1280, 720), wait=120)
    preview = vault.download(asset["asset_id"], "preview")

Every call names the API it uses: uploads and the plain asset list go to UploadAPI (docs/api.md), links
to DeliveryAPI, everything else to PortalAPI (docs/portal-api.md and the runbooks of the routes other
components add). The SDK names no rendition kind: an asset's files and the kinds in service come from
the portal (`files()`, `kinds()`), so a kind added to the service needs no new SDK.
"""

from __future__ import annotations

import mimetypes
import time
from pathlib import Path

import requests

from mediavault import _header, errors
from mediavault.endpoints import Endpoints, discover
from mediavault.transport import Transport

# States in which the pipeline still works on an asset (docs/adr/0003-asset-states.md).
WORKING = ("uploaded", "probed", "rendering")
POLL = (1, 2, 5)


def _listed(value):
    if value is None:
        return None
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(v) for v in value)
    return str(value)


class Client:
    def __init__(self, tenant: str, endpoints: Endpoints, *, session: requests.Session | None = None,
                 timeout: float = 60, sleep=time.sleep):
        self.tenant = tenant
        self.endpoints = endpoints
        self.http = Transport(tenant, session=session, timeout=timeout, sleep=sleep)
        self.sleep = sleep

    @classmethod
    def discover(cls, tenant: str, endpoint: str | None = None, **options) -> "Client":
        """A client for the APIs deployed behind `endpoint` (a development environment)."""
        return cls(tenant, discover(endpoint), **options)

    def _call(self, method: str, api: str, path: str, **kwargs) -> dict:
        return self.http.call(method, self.endpoints.base(api), path, **kwargs)[1]

    # --- uploads -----------------------------------------------------------------------------------

    def upload(self, data: bytes | None = None, *, path: str | Path | None = None, name: str | None = None,
               content_type: str | None = None, metadata: dict | None = None, duration_ms: int | None = None,
               frame: tuple[int, int] | None = None, wait: float | None = None) -> dict:
        """Upload an original: register it, PUT its bytes, and with `wait`, poll until it is finished.

        The bytes are sent with a container header in front (common/container.py), unless they start with
        one; video and audio need `duration_ms`, video and images `frame`. Returns `{"asset_id", ...}`, and
        with `wait` the asset's status when it finished.
        """
        if (data is None) == (path is None):
            raise ValueError("give the bytes or a path, not both")
        if path is not None:
            path = Path(path)
            data = path.read_bytes()
            name = name or path.name
        if not name:
            raise ValueError("a file name is required with bytes")
        content_type = content_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
        body = _header.with_header(data, content_type, duration_ms=duration_ms, frame=frame)
        registered = self._call("POST", "upload", "/assets", body={
            "filename": name, "content_type": content_type, "size_bytes": len(body), "metadata": dict(metadata or {})})
        put = registered["upload"]
        self.http.put_bytes(put["url"], body, put.get("headers") or {})
        result = {"asset_id": registered["asset_id"], "tenant_id": self.tenant, "bytes": len(body)}
        if wait:
            result.update(self.wait(registered["asset_id"], wait))
        return result

    def wait(self, asset_id: str, seconds: float = 120) -> dict:
        """Poll the asset's status until the pipeline is done with it; raises Timeout after `seconds`."""
        deadline = time.monotonic() + seconds
        polls = 0
        while True:
            found = self.status(asset_id)
            if found.get("finished") or found.get("state") not in WORKING:
                return found
            if time.monotonic() >= deadline:
                raise errors.Timeout(asset_id, found.get("state"), seconds)
            self.sleep(POLL[min(polls, len(POLL) - 1)])
            polls += 1

    # --- the library -------------------------------------------------------------------------------

    def asset(self, asset_id: str) -> dict:
        """The asset as UploadAPI shows it."""
        return self._call("GET", "upload", f"/assets/{asset_id}")

    def status(self, asset_id: str) -> dict:
        return self._call("GET", "portal", f"/assets/{asset_id}/status")

    def details(self, asset_id: str, *, metadata: bool = True) -> dict:
        return self._call("GET", "portal", f"/assets/{asset_id}", query=None if metadata else {"metadata": "false"})

    def files(self, asset_id: str) -> list[dict]:
        """The asset's files: the original, then each rendition, as the portal lists them."""
        return self._call("GET", "portal", f"/assets/{asset_id}/renditions")["files"]

    def browse(self, *, state=None, media=None, name: str | None = None, has=None, created_from=None,
               created_to=None, sort: str | None = None, order: str | None = None, page_size: int = 100):
        """Every asset that matches, page after page (the portal's `GET /assets`, without facets)."""
        query = {"state": _listed(state), "media": _listed(media), "name": name, "has": _listed(has),
                 "created_from": created_from, "created_to": created_to, "sort": sort, "order": order,
                 "limit": page_size, "facets": "false"}
        while True:
            page = self._call("GET", "portal", "/assets", query=query)
            yield from page.get("assets", [])
            if not page.get("next_cursor"):
                return
            query["cursor"] = page["next_cursor"]

    def usage(self) -> dict:
        return self._call("GET", "portal", "/usage")

    def kinds(self) -> list[str]:
        """The rendition kinds in service."""
        return [entry["kind"] for entry in self._call("GET", "portal", "/kinds")["kinds"]]

    # --- files -------------------------------------------------------------------------------------

    def link(self, asset_id: str, kind: str = "original") -> dict:
        """A time-limited download link: `{"url", "content_type", "expires_in", ...}`."""
        return self._call("GET", "delivery", f"/assets/{asset_id}/renditions/{kind}")

    def download(self, asset_id: str, kind: str = "original") -> bytes:
        return self.http.get_bytes(self.link(asset_id, kind)["url"])

    # --- shares ------------------------------------------------------------------------------------

    def share(self, asset_id: str, *, kinds: list[str] | None = None, expires_in: int | None = None,
              label: str | None = None) -> dict:
        """A new share of the asset. The answer's `token` and `url` are given this once."""
        body = {k: v for k, v in (("kinds", kinds), ("expires_in", expires_in), ("label", label)) if v is not None}
        return self._call("POST", "portal", f"/assets/{asset_id}/shares", body=body)

    def shares(self, asset_id: str) -> list[dict]:
        return self._call("GET", "portal", f"/assets/{asset_id}/shares")["shares"]

    def revoke_share(self, asset_id: str, share_id: str) -> dict:
        return self._call("DELETE", "portal", f"/assets/{asset_id}/shares/{share_id}")

    # --- analysis ----------------------------------------------------------------------------------

    def analyze(self, asset_id: str, *, analyses: list[str] | None = None, scene_threshold: float | None = None,
                reference_lufs: float | None = None) -> dict:
        body = {k: v for k, v in (("analyses", analyses), ("scene_threshold", scene_threshold),
                                  ("reference_lufs", reference_lufs)) if v is not None}
        return self._call("POST", "portal", f"/assets/{asset_id}/analysis", body=body, retry=True)

    def analysis(self, asset_id: str) -> dict | None:
        """The stored analysis, or None when the asset was never analysed."""
        try:
            return self._call("GET", "portal", f"/assets/{asset_id}/analysis")
        except errors.ApiError as exc:
            if exc.code == "not_analyzed":
                return None
            raise

    # --- webhooks ----------------------------------------------------------------------------------

    def add_webhook(self, url: str, *, events: list[str] | None = None, description: str | None = None) -> dict:
        """Register an endpoint. The answer's `secret` is given this once: keep it to verify deliveries
        (mediavault.signatures.verify)."""
        body = {k: v for k, v in (("url", url), ("events", events), ("description", description)) if v is not None}
        return self._call("POST", "portal", "/webhooks", body=body)

    def webhooks(self) -> list[dict]:
        return self._call("GET", "portal", "/webhooks")["endpoints"]

    def webhook_events(self, asset_id: str | None = None) -> list[dict]:
        """One asset's events, oldest first; or the tenant's latest events, newest first."""
        return self._call("GET", "portal", "/webhooks/events", query={"asset_id": asset_id})["events"]


# --- for partners: a share link, without an account --------------------------------------------------

def open_share(url: str, *, timeout: float = 60) -> dict:
    """What a share offers: the asset's name, media and files (ShareAPI `GET /s/{token}`)."""
    response = requests.get(url, timeout=timeout, allow_redirects=False)
    if response.status_code >= 300:
        payload = response.json() if response.content else {}
        raise errors.ApiError(response.status_code, payload.get("error", "http_error"), payload.get("message", ""),
                              method="GET", path="/s/<token>")
    return response.json()


def fetch_shared(url: str, kind: str, *, timeout: float = 300) -> bytes:
    """One file of a share. ShareAPI answers `302` to a download link; the link is fetched as it is."""
    answer = requests.get(url.rstrip("/") + "/" + kind, timeout=60, allow_redirects=False)
    if answer.status_code != 302:
        payload = answer.json() if answer.content else {}
        raise errors.ApiError(answer.status_code, payload.get("error", "http_error"), payload.get("message", ""),
                              method="GET", path=f"/s/<token>/{kind}")
    response = requests.get(answer.headers["Location"], timeout=timeout)
    if response.status_code >= 300:
        raise errors.TransferError("shared download", response.status_code)
    return response.content
