#!/usr/bin/env python3
"""Audit a finished tenant export before it is handed over: read it back as the customer will, and
check it against the rules of docs/runbooks/export.md.

    tools/audit_export.py --tenant t-devbox --export exp-20260601T000000Z-1a2b3c [--deep] [--json]

mv-export's `verify` action checks that the parts and files are the ones the export wrote. This tool
checks what they mean, from outside the function, reading the export bucket directly:

| Check | Finding when |
|---|---|
| manifest | it is not format 1, or names another tenant or export |
| parts | a part is missing or its size or SHA-256 differs from the manifest; its line count differs from its `assets` |
| totals | the assets, files, bytes or withheld files of the parts do not add up to the manifest's |
| records | a line's asset is another tenant's, is listed twice, or is in a state the portal hides |
| paths | a file's path is not one the key grammar reads (common/keys.py), or names another tenant, another asset or another kind than the entry |
| kinds | a file's kind is neither `original` nor a kind in service (profiles/), or a rendition's content type is not its profile's |
| files | a listed file is missing or its size differs (with `--deep`, its SHA-256 too); one path listed with two different sizes or checksums |
| strays | an object under the export's root that neither the manifest nor a part lists |
| key | the tenant has its own key (ADR 0010) and an object of the export is not under it |

Findings are printed one per line, at most `--limit` (default 50), then their count. The exit status is
0 for a clean export, 1 with findings, 2 when the export cannot be audited (not complete, not found).
One export of one tenant per run; nothing is changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys

from botocore.exceptions import ClientError

from _client import REPO  # noqa: F401  (puts the repository on the import path)
from common import aws, keys, profiles, tenants

BUCKET = "mv-exports"
TOP = "exports"
FORMAT = 1
OWN = ("status.json", "manifest.json")
PARTS = "assets/"
WORK = ".work/"
# What the portal hides is not exported (docs/runbooks/export.md, services/portal/visibility.py).
HIDDEN = ("deleted",)


def _named_key(used: str) -> str:
    """The key storage reports, as an alias or a key id: storage names it by its id, its ARN, the alias or
    the alias's ARN (`arn:...:alias/<name>`, also seen as `arn:...:key/alias/<name>`)."""
    tail = used.rsplit(":", 1)[-1]
    return tail[len("key/"):] if tail.startswith("key/") else tail


class Audit:
    def __init__(self, tenant_id: str, export_id: str, *, deep: bool = False, s3=None):
        self.tenant_id, self.export_id, self.deep = tenant_id, export_id, deep
        self.root = "/".join((TOP, tenant_id, export_id, ""))
        self.s3 = s3 or aws.s3()
        self.findings: list[str] = []
        self.registry = profiles.load_all()
        self.listed: dict[str, tuple[int, str]] = {}
        self.seen: set[str] = set()
        self.counts = {"assets": 0, "withheld": 0, "parts": 0}

    def find(self, text: str) -> None:
        self.findings.append(text)

    def _get(self, name: str) -> bytes | None:
        try:
            return self.s3.get_object(Bucket=BUCKET, Key=self.root + name)["Body"].read()
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                return None
            raise

    def _head(self, name: str) -> dict | None:
        try:
            return self.s3.head_object(Bucket=BUCKET, Key=self.root + name)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
                return None
            raise

    def objects(self) -> list[str]:
        """Every object under the export's root, relative to it."""
        found, token = [], None
        while True:
            page = self.s3.list_objects_v2(Bucket=BUCKET, Prefix=self.root,
                                           **({"ContinuationToken": token} if token else {}))
            found += [o["Key"][len(self.root):] for o in page.get("Contents", [])]
            token = page.get("NextContinuationToken")
            if not token:
                return found

    # --- the checks ----------------------------------------------------------------------------------

    def manifest(self) -> dict:
        data = self._get("manifest.json")
        if data is None:
            raise LookupError(f"{self.export_id} of {self.tenant_id} has no manifest: not complete, or not an export")
        manifest = json.loads(data)
        if manifest.get("format") != FORMAT:
            self.find(f"manifest: format {manifest.get('format')!r}, this tool reads format {FORMAT}")
        if manifest.get("tenant_id") != self.tenant_id or manifest.get("export_id") != self.export_id:
            self.find(f"manifest: names {manifest.get('tenant_id')}/{manifest.get('export_id')}")
        return manifest

    def part(self, entry: dict) -> None:
        data = self._get(entry["path"])
        if data is None:
            self.find(f"{entry['path']}: missing")
            return
        if len(data) != entry.get("size") or hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            self.find(f"{entry['path']}: differs from the manifest (size or SHA-256)")
        lines = [line for line in data.decode().splitlines() if line]
        if len(lines) != entry.get("assets"):
            self.find(f"{entry['path']}: {len(lines)} lines, the manifest says {entry.get('assets')}")
        for number, line in enumerate(lines, 1):
            self.line(f"{entry['path']}:{number}", json.loads(line))

    def line(self, where: str, line: dict) -> None:
        asset = line.get("asset") or {}
        asset_id = asset.get("asset_id")
        self.counts["assets"] += 1
        self.counts["withheld"] += len(line.get("withheld") or [])
        if asset.get("tenant_id") != self.tenant_id:
            self.find(f"{where}: {asset_id} belongs to {asset.get('tenant_id')}")
        if asset.get("state") in HIDDEN:
            self.find(f"{where}: {asset_id} is {asset['state']}; the portal does not show it")
        if asset_id in self.seen:
            self.find(f"{where}: {asset_id} is listed twice")
        self.seen.add(asset_id)
        for entry in line.get("files") or []:
            self.file(where, asset_id, entry)

    def file(self, where: str, asset_id: str, entry: dict) -> None:
        path, kind = entry.get("path", ""), entry.get("kind")
        try:
            parsed = keys.parse(path)
        except keys.BadKey:
            self.find(f"{where}: {path!r} is not a path of the key grammar")
            return
        if parsed.tenant_id != self.tenant_id or parsed.asset_id != asset_id or parsed.kind != kind:
            self.find(f"{where}: {path} is listed as {asset_id}'s {kind}")
        if kind != keys.ORIGINAL:
            profile = self.registry.get(kind)
            if profile is None:
                self.find(f"{where}: {path}: {kind} is not a kind in service")
            elif entry.get("content_type") != profile["content_type"]:
                self.find(f"{where}: {path}: content type {entry.get('content_type')}, its profile says "
                          f"{profile['content_type']}")
        mark = (entry.get("size"), entry.get("sha256"))
        if path in self.listed:
            if self.listed[path] != mark:
                self.find(f"{where}: {path} is listed twice with different sizes or checksums")
            return              # stored once, listed under each asset that names it
        self.listed[path] = mark
        self.stored(where, path, entry)

    def stored(self, where: str, path: str, entry: dict) -> None:
        if self.deep:
            data = self._get(path)
            if data is None or len(data) != entry.get("size") or hashlib.sha256(data).hexdigest() != entry.get("sha256"):
                self.find(f"{where}: {path}: missing, or not the file listed")
            return
        head = self._head(path)
        if head is None or head.get("ContentLength") != entry.get("size"):
            self.find(f"{where}: {path}: missing, or not {entry.get('size')} bytes")

    def totals(self, manifest: dict) -> None:
        found = {"assets": self.counts["assets"], "withheld": self.counts["withheld"],
                 "files": len(self.listed), "bytes": sum(size or 0 for size, _ in self.listed.values())}
        for name, counted in found.items():
            if manifest.get(name) != counted:
                self.find(f"totals: the parts give {counted} {name}, the manifest {manifest.get(name)}")

    def strays(self, manifest: dict) -> None:
        known = set(OWN) | {p["path"] for p in manifest.get("parts", [])} | set(self.listed)
        for name in self.objects():
            if name not in known and not name.startswith(WORK):
                self.find(f"strays: {name} is in the export but listed nowhere")
            elif name.startswith(WORK):
                self.find(f"strays: {name}: work of the export left behind after it was sealed")

    def key(self) -> None:
        alias = (tenants.get(self.tenant_id) or {}).get("kms_alias")
        if not alias:
            return
        key_id = aws.client("kms").describe_key(KeyId=alias)["KeyMetadata"]["KeyId"]
        for name in list(OWN) + list(self.listed):
            head = self._head(name)
            if head is not None and _named_key(head.get("SSEKMSKeyId") or "") not in (alias, key_id):
                self.find(f"key: {name} is not under the tenant's own key")

    def run(self) -> dict:
        manifest = self.manifest()
        for entry in manifest.get("parts", []):
            self.counts["parts"] += 1
            self.part(entry)
        self.totals(manifest)
        self.strays(manifest)
        self.key()
        return {"tenant_id": self.tenant_id, "export_id": self.export_id, "deep": self.deep,
                "assets": self.counts["assets"], "files": len(self.listed), "parts": self.counts["parts"],
                "findings": len(self.findings)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--export", required=True)
    parser.add_argument("--deep", action="store_true", help="read every file and compare its SHA-256")
    parser.add_argument("--limit", type=int, default=50, help="findings to print (default 50)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    audit = Audit(args.tenant, args.export, deep=args.deep)
    try:
        summary = audit.run()
    except LookupError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(dict(summary, first_findings=audit.findings[:args.limit]), indent=1))
    else:
        for finding in audit.findings[:args.limit]:
            print(finding)
        more = len(audit.findings) - args.limit
        print(("... and %d more\n" % more if more > 0 else "") +
              f"{summary['assets']} assets, {summary['files']} files in {summary['parts']} parts: "
              f"{summary['findings']} finding(s)")
    return 1 if audit.findings else 0


if __name__ == "__main__":
    sys.exit(main())
