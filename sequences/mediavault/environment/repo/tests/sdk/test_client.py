"""The SDK's client against a stand-in for the APIs: which API each call goes to, what it sends, what it
retries and what it does not, and how errors reach the program."""

from __future__ import annotations

import unittest

from tests.sdk import sdk_env
from tests.sdk.sdk_env import Response, Session

from common import container  # noqa: E402
from mediavault import ApiError, Client, Endpoints, Timeout, discover  # noqa: E402

ENDPOINTS = Endpoints(upload="https://up.example/prod", delivery="https://dl.example/prod",
                      portal="https://portal.example/prod", shares="https://share.example/prod")
TENANT = "t-devsdk"


class Base(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.slept: list[float] = []
        self.client = Client(TENANT, ENDPOINTS, session=self.session, sleep=self.slept.append)


class Uploads(Base):
    def registered(self, sent):
        self.assertEqual(sent["url"], "https://up.example/prod/assets")
        return Response(201, {"asset_id": "ast-1", "state": "uploaded",
                              "upload": {"method": "PUT", "url": "https://bucket.example/put?sig=1",
                                         "headers": {"Content-Type": "video/quicktime"}, "expires_in": 900}})

    def test_an_upload_registers_puts_and_waits(self):
        self.session.on("POST", "/assets", self.registered)
        self.session.on("GET", "/assets/ast-1/status", [
            Response(200, {"asset_id": "ast-1", "state": "probed", "finished": False}),
            Response(200, {"asset_id": "ast-1", "state": "rendering", "finished": False}),
            Response(200, {"asset_id": "ast-1", "state": "rendering", "finished": False}),
            Response(200, {"asset_id": "ast-1", "state": "ready", "finished": True})])
        result = self.client.upload(b"payload", name="clip.mov", duration_ms=30000, frame=(1280, 720),
                                    metadata={"title": "Opening"}, wait=60)
        registered = self.session.sent[0]
        self.assertEqual(registered["headers"]["X-Tenant-Id"], TENANT)
        self.assertEqual(registered["body"]["filename"], "clip.mov")
        self.assertEqual(registered["body"]["content_type"], "video/quicktime")
        self.assertEqual(registered["body"]["size_bytes"], container.SIZE + len(b"payload"))
        self.assertEqual(registered["body"]["metadata"], {"title": "Opening"})
        put, = self.session.puts
        self.assertEqual(put["headers"], {"Content-Type": "video/quicktime"})
        self.assertEqual(container.parse(put["data"])["duration_ms"], 30000)
        self.assertEqual(put["data"][container.SIZE:], b"payload")
        self.assertEqual((result["asset_id"], result["state"]), ("ast-1", "ready"))
        self.assertEqual(self.slept, [1, 2, 5])
        self.assertTrue(all(s["url"].startswith("https://portal.example/prod") for s in self.session.sent[1:]))

    def test_registration_is_not_retried(self):
        self.session.on("POST", "/assets", Response(503, {"error": "unavailable"}))
        with self.assertRaises(ApiError) as caught:
            self.client.upload(b"x", name="a.mp3", duration_ms=1000)
        self.assertEqual((caught.exception.status, len(self.session.sent)), (503, 1))
        self.assertEqual(self.session.puts, [])

    def test_waiting_has_a_deadline(self):
        self.session.on("GET", "/assets/ast-1/status", lambda s: Response(200, {"state": "rendering", "finished": False}))
        with self.assertRaises(Timeout) as caught:
            self.client.wait("ast-1", 0)
        self.assertEqual(caught.exception.state, "rendering")

    def test_bytes_or_a_path(self):
        with self.assertRaises(ValueError):
            self.client.upload(name="a.mov")
        with self.assertRaises(ValueError):
            self.client.upload(b"x")


class Library(Base):
    def test_reads_are_retried_when_the_service_is_busy(self):
        self.session.on("GET", "/usage", [Response(503, {}), Response(429, {}),
                                          Response(200, {"used_bytes": 10, "quota_bytes": 100})])
        self.assertEqual(self.client.usage()["used_bytes"], 10)
        self.assertEqual(len(self.session.sent), 3)
        self.assertEqual(len(self.slept), 2)

    def test_errors_carry_the_code_and_request_id(self):
        self.session.on("GET", "/assets/ast-9/renditions", Response(404, {"error": "not_found", "message": "no such asset"},
                                                                    headers={"X-Request-Id": "req-1"}))
        with self.assertRaises(ApiError) as caught:
            self.client.files("ast-9")
        error = caught.exception
        self.assertEqual((error.status, error.code, error.request_id, error.not_found), (404, "not_found", "req-1", True))
        self.assertEqual(len(self.session.sent), 1)          # a 404 is an answer, not a reason to retry

    def test_browse_follows_the_cursor(self):
        pages = [Response(200, {"assets": [{"asset_id": "a"}, {"asset_id": "b"}], "next_cursor": "c1"}),
                 Response(200, {"assets": [{"asset_id": "c"}]})]
        self.session.on("GET", "/assets", pages)
        found = [a["asset_id"] for a in self.client.browse(state=["ready", "partial"], media="video", page_size=2)]
        self.assertEqual(found, ["a", "b", "c"])
        first, second = (sdk_env.query(s) for s in self.session.sent)
        self.assertEqual((first["state"], first["media"], first["facets"], first["limit"]), ("ready,partial", "video", "false", 2))
        self.assertNotIn("cursor", first)
        self.assertEqual(second["cursor"], "c1")

    def test_kinds_come_from_the_service(self):
        self.session.on("GET", "/kinds", Response(200, {"kinds": [{"kind": "k1"}, {"kind": "k2"}], "retired": []}))
        self.assertEqual(self.client.kinds(), ["k1", "k2"])

    def test_links_and_downloads(self):
        self.session.on("GET", "/assets/ast-1/renditions/original",
                        Response(200, {"url": "https://bucket.example/get?sig=2", "expires_in": 300}))
        self.assertEqual(self.client.link("ast-1")["url"], "https://bucket.example/get?sig=2")
        self.assertTrue(self.session.sent[0]["url"].startswith("https://dl.example/prod/"))


class Features(Base):
    def test_shares(self):
        self.session.on("POST", "/assets/ast-1/shares", Response(201, {"share_id": "shr-1", "token": "tok"}))
        self.session.on("GET", "/assets/ast-1/shares", Response(200, {"shares": [{"share_id": "shr-1"}]}))
        self.session.on("DELETE", "/assets/ast-1/shares/shr-1", Response(200, {"share_id": "shr-1", "status": "revoked"}))
        self.assertEqual(self.client.share("ast-1", expires_in=600)["token"], "tok")
        self.assertEqual(self.session.sent[0]["body"], {"expires_in": 600})
        self.assertEqual(self.client.shares("ast-1"), [{"share_id": "shr-1"}])
        self.assertEqual(self.client.revoke_share("ast-1", "shr-1")["status"], "revoked")

    def test_analysis(self):
        self.session.on("GET", "/assets/ast-1/analysis", [
            Response(404, {"error": "not_analyzed"}), Response(200, {"status": "current"})])
        self.session.on("POST", "/assets/ast-1/analysis", Response(200, {"status": "current"}))
        self.assertIsNone(self.client.analysis("ast-1"))
        self.assertEqual(self.client.analyze("ast-1", analyses=["loudness"], reference_lufs=-16)["status"], "current")
        self.assertEqual(self.session.sent[1]["body"], {"analyses": ["loudness"], "reference_lufs": -16})
        self.assertEqual(self.client.analysis("ast-1")["status"], "current")

    def test_other_analysis_errors_are_raised(self):
        self.session.on("GET", "/assets/ast-1/analysis", Response(404, {"error": "not_found"}))
        with self.assertRaises(ApiError):
            self.client.analysis("ast-1")

    def test_webhooks(self):
        self.session.on("POST", "/webhooks", Response(201, {"endpoint_id": "wh_1", "secret": "s"}))
        self.session.on("GET", "/webhooks/events", Response(200, {"events": [{"event_id": "evt_1"}]}))
        self.assertEqual(self.client.add_webhook("https://hooks.example/in")["secret"], "s")
        self.assertEqual(self.client.webhook_events("ast-1"), [{"event_id": "evt_1"}])
        self.assertEqual(sdk_env.query(self.session.sent[-1]), {"asset_id": "ast-1"})


class Discovery(unittest.TestCase):
    def test_stages_are_found_by_name(self):
        class Gateway:
            def __init__(self):
                self.pages = [{"items": [{"name": "UploadAPI", "id": "u1"}, {"name": "PortalAPI", "id": "p1"}],
                               "position": "next"},
                              {"items": [{"name": "DeliveryAPI", "id": "d1"}, {"name": "ShareAPI", "id": "s1"}]}]

            def get_rest_apis(self, limit, position=None):
                return self.pages.pop(0)

        found = discover("http://localstack:4566", client=Gateway())
        self.assertEqual(found.upload, "http://localstack:4566/restapis/u1/prod/_user_request_")
        self.assertEqual(found.shares, "http://localstack:4566/restapis/s1/prod/_user_request_")

    def test_a_missing_api_is_named(self):
        class Gateway:
            def get_rest_apis(self, limit, position=None):
                return {"items": [{"name": "UploadAPI", "id": "u1"}]}

        with self.assertRaises(LookupError) as caught:
            discover("http://localstack:4566", client=Gateway())
        self.assertIn("PortalAPI", str(caught.exception))
        with self.assertRaises(ValueError):
            Endpoints(upload="u", delivery="d", portal="p").base("shares")


if __name__ == "__main__":
    unittest.main()
