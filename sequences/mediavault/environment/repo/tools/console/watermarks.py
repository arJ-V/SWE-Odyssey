"""mvctl watermarks: the image stamped into a tenant's previews.

    mvctl watermarks show ID [--json]                     where the tenant's watermark is
    mvctl watermarks images ID [--json]                   the tenant's images in the console's store
    mvctl watermarks upload ID FILE [--use] --reason WHY  store an image (PNG or JPEG, at most 512 KiB)
    mvctl watermarks use ID SHA256 --reason WHY           point the watermark at a stored image
    mvctl watermarks clear ID --reason WHY                stop stamping the tenant's previews

The tenant record's `watermark` says where the image is; the console reads it on every command.
The console stores images by their SHA-256, so uploading the same file twice stores it once, and a
tenant can go back to any image it had. Previews rendered after a change carry the new mark;
previews already stored keep theirs (`mvctl rerender` renders an asset's again).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import mimetypes
from pathlib import Path

from tools.console import _api, _show

COMMAND = "watermarks"
ACTIONS = ("show", "images", "upload", "use", "clear")
TYPES = {".png": "image/png", ".jpeg": "image/jpeg", ".jpg": "image/jpeg"}


def handles(argv: list[str]) -> bool:
    return len(argv) >= 1 and argv[0] == COMMAND


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="mvctl watermarks", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="action", required=True)
    p = sub.add_parser("show", help="where the tenant's watermark is")
    p.add_argument("tenant")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("images", help="the tenant's stored images")
    p.add_argument("tenant")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("upload", help="store an image for the tenant")
    p.add_argument("tenant")
    p.add_argument("file", type=Path)
    p.add_argument("--content-type", help="image/png or image/jpeg (default: from the file name)")
    p.add_argument("--use", action="store_true", help="also point the tenant's watermark at it")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("use", help="point the watermark at a stored image")
    p.add_argument("tenant")
    p.add_argument("sha256")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("clear", help="stop stamping the tenant's previews")
    p.add_argument("tenant")
    p.add_argument("--reason", required=True)
    return top


def _current(client: _api.Client, tenant: str) -> dict:
    return client.get(_api.path("tenants", tenant, "watermark"))


def show(client: _api.Client, args) -> None:
    answer = _current(client, args.tenant)
    if args.json:
        _show.as_json(answer)
        return
    location = answer["watermark"]
    if not location:
        print(f"{answer['tenant_id']}: no watermark; previews are not stamped")
        return
    print(f"{answer['tenant_id']}: bucket {location['bucket']}, key {location['key']}")
    if not answer["held"]:
        print("    not in the console's store; the console does not inspect it")
        return
    image = answer["image"]
    if not image.get("readable"):
        print(f"    the image cannot be read ({image.get('error')}): previews of new uploads will fail")
        return
    print(f"    {_show.size(image['bytes'])}  {image.get('content_type') or '-'}  sha256 {image['sha256']}")


def images(client: _api.Client, args) -> None:
    answer = client.get(_api.path("tenants", args.tenant, "watermark", "images"))
    if args.json:
        _show.as_json(answer)
        return
    rows = [dict(image, size=_show.size(image["bytes"]), used="in use" if image["in_use"] else "")
            for image in answer["images"]]
    if not rows:
        print(f"{answer['tenant_id']}: no images stored through the console")
        return
    _show.table(rows, [("sha256", "sha256"), ("type", "content_type"), ("size", "size"),
                       ("stored", "stored_at"), ("", "used")])


def content_type(path: Path, given: str | None) -> str:
    if given:
        return given
    guessed = TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0]
    if not guessed:
        raise SystemExit(f"mvctl watermarks: cannot tell the type of {path.name}; pass --content-type")
    return guessed


def upload(client: _api.Client, args) -> None:
    data = args.file.read_bytes()
    body = {"content_type": content_type(args.file, args.content_type),
            "data": base64.b64encode(data).decode(), "reason": args.reason}
    if args.use:
        body.update(use=True, expect=_current(client, args.tenant)["watermark"])
    answer = client.post(_api.path("tenants", args.tenant, "watermark", "images"), body)
    image = answer["image"]
    stored = "already stored" if image["reused"] else "stored"
    print(f"{args.tenant}: {stored} {image['sha256']} ({_show.size(image['bytes'])})")
    if hashlib.sha256(data).hexdigest() != image["sha256"]:
        print("    warning: the stored image's sha256 is not the file's")
    if args.use:
        print("    watermark already points at it" if answer.get("unchanged")
              else f"    watermark now points at it (audit entry {answer['audit_entry']})")


def use(client: _api.Client, args) -> None:
    seen = _current(client, args.tenant)["watermark"]
    answer = client.put(_api.path("tenants", args.tenant, "watermark"),
                        {"sha256": args.sha256, "reason": args.reason, "expect": seen})
    if answer.get("unchanged"):
        print(f"{args.tenant}: the watermark already points at {args.sha256}")
        return
    print(f"{args.tenant}: watermark now {args.sha256} (audit entry {answer['audit_entry']}); "
          "previews rendered from now on carry it")


def clear(client: _api.Client, args) -> None:
    seen = _current(client, args.tenant)["watermark"]
    answer = client.delete(_api.path("tenants", args.tenant, "watermark"), {"reason": args.reason, "expect": seen})
    if answer.get("unchanged"):
        print(f"{args.tenant}: no watermark to clear")
        return
    print(f"{args.tenant}: watermark cleared (audit entry {answer['audit_entry']}); new previews are not stamped")


RUN = {"show": show, "images": images, "upload": upload, "use": use, "clear": clear}


def main(argv: list[str], client: _api.Client | None = None) -> int:
    args = parser().parse_args(argv[1:])
    return _api.run(COMMAND, RUN[args.action], client or _api.Client(), args)
