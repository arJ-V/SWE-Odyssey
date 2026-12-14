"""The AdminAPI as deployed: the component's routes are the function's, the role covers what the
function touches, and the runbook documents every route."""

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tests.console import console_env  # noqa: E402


def component():
    sys.path.insert(0, str(REPO / "deploy"))
    try:
        spec = importlib.util.spec_from_file_location("components_admin_api", REPO / "deploy" / "components" / "admin_api.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(REPO / "deploy"))


class Component(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        console_env.install()
        cls.handler = console_env.load_admin()
        cls.component = component()
        cls.policy = json.loads((REPO / "iam" / "mv-admin-role.json").read_text())

    @classmethod
    def tearDownClass(cls):
        console_env.unload()
        console_env.uninstall()

    def test_published_routes_are_the_functions(self):
        published = {(r["method"], r["path"]) for r in self.component.ROUTES}
        self.assertEqual(published, set(self.handler.ROUTES))
        self.assertTrue(all(r["function"] == self.component.FUNCTION for r in self.component.ROUTES))
        self.assertIsInstance(self.component.REVISION, int)

    def test_runbook_lists_every_route(self):
        runbook = (REPO / "docs" / "runbooks" / "console.md").read_text()
        for method, path in self.handler.ROUTES:
            self.assertRegex(runbook, rf"`{method} {re.escape(path)}`", f"{method} {path}")

    def _allowed(self, action: str, resource: str) -> bool:
        def matches(pattern, value):
            return re.fullmatch(re.escape(pattern).replace(r"\*", ".*"), value) is not None
        for statement in self.policy["Statement"]:
            actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
            resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
            if any(matches(a, action) for a in actions) and any(matches(r, resource) for r in resources):
                return True
        return False

    def test_role_covers_the_tables_and_bucket(self):
        table = "arn:aws:dynamodb:us-east-1:000000000000:table/"
        for action, resource in (("dynamodb:TransactWriteItems", table + "tenants"),
                                 ("dynamodb:TransactWriteItems", table + "audit"),
                                 ("dynamodb:UpdateItem", table + "tenants"),
                                 ("dynamodb:PutItem", table + "audit"),
                                 ("dynamodb:Query", table + "audit/index/by-operator"),
                                 ("dynamodb:Query", table + "assets"),
                                 ("dynamodb:Scan", table + "tenants"),
                                 ("s3:PutObject", f"arn:aws:s3:::{self.component.BRANDING_BUCKET}/watermark/t-x/a.png"),
                                 ("s3:GetObject", f"arn:aws:s3:::{self.component.BRANDING_BUCKET}/watermark/t-x/a.png"),
                                 ("kms:DescribeKey", "arn:aws:kms:us-east-1:000000000000:key/k")):
            self.assertTrue(self._allowed(action, resource), f"{action} on {resource}")

    def test_role_cannot_write_assets_or_create_keys(self):
        table = "arn:aws:dynamodb:us-east-1:000000000000:table/"
        for action in ("dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"):
            self.assertFalse(self._allowed(action, table + "assets"), action)
        for action in ("kms:CreateKey", "kms:CreateAlias", "kms:ScheduleKeyDeletion"):
            self.assertFalse(self._allowed(action, "arn:aws:kms:us-east-1:000000000000:key/k"), action)

    def test_same_bucket_in_component_and_function(self):
        branding = console_env.admin_module("branding")
        self.assertEqual(self.component.BRANDING_BUCKET, branding.BUCKET)
        audit = sys.modules["common.audit"]
        self.assertEqual(self.component.AUDIT_TABLE, audit.AUDIT_TABLE)


if __name__ == "__main__":
    unittest.main()
