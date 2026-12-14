"""tools/replay_webhooks.py: events found as the tenant finds them, a dry run by default, one replay
action per event with --yes, expired events skipped, dead letters moved only with --yes."""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout

from tests.indexer import indexer_env
from tests.tooling import tools_env

TENANT = "t-devhooks"


def event(number: int, at: int, kind: str = "asset.ready", **extra) -> dict:
    return dict({"event_id": f"evt_{number}", "type": kind, "asset_id": f"ast-{number}", "created_at": at}, **extra)


class Replay(unittest.TestCase):
    def setUp(self):
        self.fake = indexer_env.install()
        self.invoked: list[dict] = []
        self.fake.lam.functions["mv-webhooks"] = self.webhooks
        self.tool = tools_env.tool("replay_webhooks")
        self.requests: list[str] = []
        self.pages = {None: {"events": [event(5, 500), event(4, 400, "asset.deleted"), event(3, 300)], "next": "c1"},
                      "c1": {"events": [event(2, 200), event(1, 100)], "next": None}}
        self.tool.call = self.portal
        self.tool.checked = lambda answer: answer

    def tearDown(self):
        indexer_env.uninstall()

    def webhooks(self, payload: dict) -> dict:
        self.invoked.append(payload)
        if payload["action"] == "replay":
            return {"ok": True, "queued": 1, "event_id": payload["event_id"]}
        return {"ok": True, "moved": 0, "left": 0} if payload["action"] == "redrive" else {"ok": True, "deliveries": {}}

    def portal(self, method, api, path, tenant, body=None):
        self.assertEqual((method, api, tenant), ("GET", "PortalAPI", TENANT))
        self.requests.append(path)
        if "asset_id=" in path:
            return {"asset_id": "ast-7", "events": [event(7, 700), event(8, 800, "asset.deleted", expired=True)]}
        cursor = path.split("cursor=")[1] if "cursor=" in path else None
        return self.pages[cursor]

    def run_tool(self, *argv) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = self.tool.main(list(argv))
        return code, out.getvalue()

    def test_a_window_reads_back_until_it_starts(self):
        found = self.tool.window_events(TENANT, 350, 500)
        self.assertEqual([e["event_id"] for e in found], ["evt_4"])
        self.assertEqual(len(self.requests), 1)                  # evt_3 is older than the window: no second page
        self.assertEqual([e["event_id"] for e in self.tool.window_events(TENANT, 0, None)],
                         ["evt_1", "evt_2", "evt_3", "evt_4", "evt_5"])

    def test_a_dry_run_sends_nothing(self):
        code, out = self.run_tool("--tenant", TENANT, "--since", "250", "--type", "asset.ready")
        self.assertEqual(code, 0)
        self.assertEqual(self.invoked, [])
        self.assertIn("would replay    evt_3", out)
        self.assertIn("would replay    evt_5", out)
        self.assertNotIn("evt_4", out)
        self.assertIn("dry run: 2 event(s)", out)

    def test_yes_replays_each_event_once(self):
        code, out = self.run_tool("--tenant", TENANT, "--asset", "ast-7", "--endpoint", "wh_1", "--yes")
        self.assertEqual(code, 0)
        self.assertEqual(self.invoked, [{"action": "replay", "tenant_id": TENANT, "event_id": "evt_7", "endpoint_id": "wh_1"}])
        self.assertIn("skip (expired)  evt_8", out)

    def test_one_event_by_id(self):
        self.run_tool("--tenant", TENANT, "--event", "evt_42", "--yes")
        self.assertEqual(self.invoked, [{"action": "replay", "tenant_id": TENANT, "event_id": "evt_42"}])

    def test_a_refused_replay_fails_the_run(self):
        self.fake.lam.functions["mv-webhooks"] = lambda p: {"ok": False, "error": "no such event"}
        code, out = self.run_tool("--tenant", TENANT, "--event", "evt_42", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("not replayed  evt_42: no such event", out)

    def test_redrive_needs_yes(self):
        self.run_tool("--redrive")
        self.assertEqual([p["action"] for p in self.invoked], ["stats"])
        self.run_tool("--redrive", "--tenant", TENANT, "--limit", "5", "--yes")
        self.assertEqual(self.invoked[-1], {"action": "redrive", "limit": 5, "tenant_id": TENANT})

    def test_moments(self):
        self.assertEqual(self.tool.moment("2026-06-01"), 1780272000)
        self.assertEqual(self.tool.moment("2026-06-01T00:00:10Z"), 1780272010)
        self.assertEqual(self.tool.moment("1780272000"), 1780272000)


if __name__ == "__main__":
    unittest.main()
