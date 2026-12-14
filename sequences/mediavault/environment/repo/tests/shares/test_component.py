"""The shares component, role and runbook agree with the function.

- The owner's routes go to the PortalAPI through its contribution hook, the partner's to ShareAPI,
  and the function answers exactly those.
- The role covers every call and nothing more: the shares table, reads of the catalog, delivery.
- No kind is named in the function; the runbook lists every route and error code.
"""

from __future__ import annotations

import re
import unittest

from tests.indexer import indexer_env, statics

REPO = statics.REPO
SERVICE = REPO / "services" / "shares"


class Component(unittest.TestCase):
    def setUp(self):
        self.component = statics.load_component("shares")
        indexer_env.load("shares")
        import owner_routes
        import partner_routes
        self.owner, self.partner = owner_routes, partner_routes

    def tearDown(self):
        indexer_env.unload("shares")

    def test_routes_are_the_functions(self):
        self.assertEqual({(r["method"], r["path"]) for r in self.component.PORTAL_ROUTES}, set(self.owner.ROUTES))
        self.assertEqual({(r["method"], r["path"]) for r in self.component.ROUTES}, set(self.partner.ROUTES))
        self.assertEqual({r["function"] for r in self.component.PORTAL_ROUTES + self.component.ROUTES}, {"mv-shares"})

    def test_the_portal_takes_the_owner_routes(self):
        portal = statics.load_component("portal_api")
        found = portal.contributions()
        routes, revision = found["shares"]
        self.assertEqual(routes, self.component.PORTAL_ROUTES)
        self.assertIn(f"shares.{revision}", portal.published_revision(found))
        delivery = statics.load_component("delivery_api")
        self.assertTrue(delivery.ORDER < self.component.ORDER < portal.ORDER)


class Role(unittest.TestCase):
    def test_the_role_covers_every_call_and_no_more(self):
        granted = statics.grants("mv-shares-role")
        store_calls = statics.dynamodb_calls(REPO / "common" / "shares.py")
        self.assertEqual({statics.action(c) for c in store_calls}, granted["table/shares"])
        self.assertEqual(granted["table/shares/index/by-asset"], granted["table/shares"])
        self.assertEqual(granted["table/assets"], {"dynamodb:GetItem"})
        self.assertEqual(granted["function:mv-deliver"], {"lambda:InvokeFunction"})
        self.assertEqual(set(granted), {"table/shares", "table/shares/index/by-asset", "table/assets", "table/tenants",
                                        "function:mv-deliver"})

    def test_the_function_reaches_dynamodb_and_lambda_only(self):
        for path in list(SERVICE.glob("*.py")) + [REPO / "common" / "shares.py"]:
            for found in re.findall(r"aws\.(?:client\(\"([a-z0-9]+)\"\)|([a-z0-9]+)\(\))", path.read_text()):
                self.assertIn(found[0] or found[1], ("dynamodb", "lambda"), path.name)


class Sources(unittest.TestCase):
    def test_no_kind_is_named(self):
        for path in sorted(SERVICE.glob("*.py")) + [REPO / "common" / "shares.py"]:
            self.assertEqual(statics.kind_names_in(path), [], path.name)

    def test_the_runbook_lists_every_route_and_error(self):
        text = (REPO / "docs" / "runbooks" / "shares.md").read_text()
        component = statics.load_component("shares")
        for route in component.PORTAL_ROUTES + component.ROUTES:
            self.assertIn(f"{route['method']} {route['path']}", text)
        codes = {"expired", "revoked"}                 # 410 with the share's state as the code (rules.state)
        for path in SERVICE.glob("*.py"):
            codes |= set(re.findall(r"ApiError\(\d+, \"([a-z_]+)\"", path.read_text()))
        for code in sorted(codes - {"no_route"}):
            self.assertIn(f"`{code}`", text, code)


if __name__ == "__main__":
    unittest.main()
