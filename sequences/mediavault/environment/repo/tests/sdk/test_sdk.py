"""The SDK's own promises: one container header implementation, signatures the service makes verify, a
wheel that carries the header module unchanged, and no rendition kind named anywhere in it."""

from __future__ import annotations

import hashlib
import base64
import importlib
import importlib.util
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.sdk import sdk_env

REPO = sdk_env.REPO
SDK = sdk_env.SDK

from common import container  # noqa: E402
from mediavault import _header, signatures  # noqa: E402


def upload_tool():
    """tools/upload.py's module, imported as the tools import each other."""
    tools = str(REPO / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    return importlib.import_module("upload")


def signing():
    """services/webhooks/signing.py, the signing side."""
    from tests.indexer import indexer_env
    indexer_env.unload("webhooks")
    module = indexer_env.load("webhooks", "signing")
    indexer_env.unload("webhooks")
    return module


class Header(unittest.TestCase):
    def test_the_sdk_uses_the_one_implementation(self):
        self.assertEqual(Path(_header.container.__file__).resolve(), (REPO / "common" / "container.py").resolve())
        self.assertEqual(_header.MAGIC, container.MAGIC)

    def test_the_same_bytes_as_the_upload_tool(self):
        tool = upload_tool()
        payload = bytes(range(256)) * 4
        cases = [("video/quicktime", 30000, (1280, 720)), ("audio/mpeg", 12345, None), ("image/jpeg", None, (640, 480))]
        for content_type, duration, frame in cases:
            ours = _header.with_header(payload, content_type, duration_ms=duration, frame=frame)
            theirs = tool.with_header(payload, content_type, duration or 0, "x".join(map(str, frame or (1, 1))))
            self.assertEqual(ours, theirs, content_type)
            self.assertEqual(container.parse(ours)["media_type"], content_type.split("/")[0])

    def test_headers_are_written_once(self):
        once = _header.with_header(b"abc", "video/mp4", duration_ms=1000, frame=(2, 2))
        self.assertEqual(_header.with_header(once, "video/mp4", duration_ms=5000, frame=(4, 4)), once)
        self.assertEqual(_header.with_header(b"%PDF", "application/pdf"), b"%PDF")

    def test_what_a_header_needs(self):
        with self.assertRaises(ValueError):
            _header.with_header(b"x", "video/mp4", frame=(2, 2))
        with self.assertRaises(ValueError):
            _header.with_header(b"x", "image/png")
        self.assertEqual(_header.read(_header.with_header(b"x", "audio/wav", duration_ms=900))["duration_ms"], 900)


class Signatures(unittest.TestCase):
    def setUp(self):
        self.signing = signing()
        self.body = b'{"id":"evt_1","type":"asset.ready"}'

    def test_what_the_service_signs_the_sdk_accepts(self):
        value = self.signing.header(["s3cret"], 1780272000, self.body)
        self.assertTrue(signatures.verify("s3cret", value, self.body, now=1780272000 + 60))
        self.assertTrue(self.signing.verify("s3cret", value, self.body, 1780272060))

    def test_either_secret_during_a_rotation(self):
        value = self.signing.header(["new", "old"], 1780272000, self.body)
        for secret in ("new", "old"):
            self.assertTrue(signatures.verify(secret, value, self.body, now=1780272000))
        self.assertFalse(signatures.verify("other", value, self.body, now=1780272000))

    def test_what_is_refused(self):
        value = self.signing.header(["s3cret"], 1780272000, self.body)
        self.assertFalse(signatures.verify("s3cret", value, self.body + b" ", now=1780272000))
        self.assertFalse(signatures.verify("s3cret", value, self.body, now=1780272000 + 301))
        self.assertFalse(signatures.verify("s3cret", "v1=abc", self.body, now=1780272000))
        self.assertFalse(signatures.verify("s3cret", "", self.body, now=1780272000))
        with self.assertRaises(TypeError):
            signatures.verify("s3cret", value, self.body.decode(), now=1780272000)

    def test_the_same_tolerance(self):
        self.assertEqual(signatures.TOLERANCE_SEC, self.signing.TOLERANCE_SEC)
        self.assertEqual(signatures.HEADER, self.signing.HEADER)


class Wheel(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("sdk_build", SDK / "build.py")
        self.build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.build)
        self.out = Path(tempfile.mkdtemp(prefix="sdk-wheel-"))

    def tearDown(self):
        for path in self.out.glob("*"):
            path.unlink()
        self.out.rmdir()

    def test_the_wheel_carries_the_container_module_unchanged(self):
        wheel = self.build.build(self.out)
        with zipfile.ZipFile(wheel) as archive:
            self.assertEqual(archive.read("mediavault/_container.py"), (REPO / "common" / "container.py").read_bytes())
            for path in (SDK / "mediavault").glob("*.py"):
                self.assertEqual(archive.read(f"mediavault/{path.name}"), path.read_bytes())
            record = archive.read(f"mediavault-{self.build.version()}.dist-info/RECORD").decode()
            for line in record.splitlines():
                name, digest, size = line.split(",")
                if digest:
                    data = archive.read(name)
                    expected = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
                    self.assertEqual((digest, int(size)), ("sha256=" + expected, len(data)), name)

    def test_builds_are_reproducible(self):
        first = self.build.build(self.out).read_bytes()
        second = self.build.build(self.out).read_bytes()
        self.assertEqual(first, second)

    def test_the_version_is_the_packages(self):
        import mediavault
        self.assertEqual(self.build.version(), mediavault.__version__)
        self.assertIn(f'version = "{mediavault.__version__}"', (SDK / "pyproject.toml").read_text())


class Sources(unittest.TestCase):
    def test_no_kind_is_named(self):
        from tests.indexer import statics
        for path in sorted((SDK / "mediavault").glob("*.py")) + [SDK / "build.py"]:
            self.assertEqual(statics.kind_names_in(path), [], path.name)


if __name__ == "__main__":
    unittest.main()
