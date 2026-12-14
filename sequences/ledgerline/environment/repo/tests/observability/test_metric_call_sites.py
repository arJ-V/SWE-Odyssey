"""Every place a function publishes metrics names catalogued metrics, its own function and allowed
dimensions; and the functions publish what they did (run in process against the payout fakes)."""

import ast
import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests" / "payouts"))

from common import metrics, timeutil  # noqa: E402


def _function_names() -> dict[str, str]:
    """services/<dir> -> its function name, from the deploy components (FUNCTION and package_service)."""
    out = {}
    for path in sorted((REPO / "deploy" / "components").glob("*.py")):
        tree = ast.parse(path.read_text())
        function = next((node.value.value for node in tree.body if isinstance(node, ast.Assign)
                         and any(isinstance(t, ast.Name) and t.id == "FUNCTION" for t in node.targets)
                         and isinstance(node.value, ast.Constant)), None)
        if not function:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "package_service" and node.args:
                parts = [n.value for n in sorted((n for n in ast.walk(node.args[0]) if isinstance(n, ast.Constant)
                                                  and isinstance(n.value, str)), key=lambda n: n.col_offset)]
                if len(parts) >= 2 and parts[0] == "services":
                    out.setdefault(parts[1], function)
    return out


def _call_sites():
    """(path, call node, module tree) for every metrics.emit / metrics.timed call in services/."""
    for path in sorted((REPO / "services").glob("*/*.py")):
        if " 2" in path.name:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("emit", "timed")
                    and getattr(node.func.value, "id", "") == "metrics"):
                yield path, node, tree


def _metric_names(node, tree) -> list[str]:
    """Metric names a call publishes: a dict literal's keys, or the keys of a *_METRICS mapping."""
    if len(node.args) < 2:
        return []
    values = node.args[1]
    if isinstance(values, ast.Dict):
        return [k.value for k in values.keys if isinstance(k, ast.Constant)]
    if isinstance(values, ast.Call) and getattr(values.func, "attr", "") == "counts_of":
        mapping = values.args[1]
        name = getattr(mapping, "id", None)
        for assign in tree.body:
            if isinstance(assign, ast.Assign) and any(getattr(t, "id", None) == name for t in assign.targets):
                return [k.value for k in assign.value.keys]
    raise AssertionError(f"line {node.lineno}: metric names must be literal (a dict or a *_METRICS mapping)")


class CallSiteTest(unittest.TestCase):
    def test_there_are_call_sites(self):
        self.assertGreaterEqual(len(list(_call_sites())), 8)

    def test_call_sites_name_catalogued_metrics_and_their_own_function(self):
        functions = _function_names()
        for path, node, tree in _call_sites():
            where = f"{path.relative_to(REPO)}:{node.lineno}"
            with self.subTest(where=where):
                self.assertIsInstance(node.args[0], ast.Constant, f"{where}: the function name must be literal")
                self.assertEqual(node.args[0].value, functions.get(path.parent.name),
                                 f"{where}: publishes as {node.args[0].value}, but this directory is packaged as "
                                 f"{functions.get(path.parent.name)}")
                for name in _metric_names(node, tree):
                    self.assertIn(name, metrics.CATALOG, f"{where}: {name} is not in common/metrics.py CATALOG")
                for keyword in node.keywords:
                    if keyword.arg not in (None, "sink"):
                        self.assertIn(keyword.arg, metrics.DIMENSIONS, f"{where}: dimension {keyword.arg}")

    def test_every_catalogued_metric_is_published_somewhere(self):
        published = {"Duration"}
        for _, node, tree in _call_sites():
            published |= set(_metric_names(node, tree))
        self.assertEqual(sorted(set(metrics.CATALOG) - published), [])


class PublishedByTheFunctionsTest(unittest.TestCase):
    def setUp(self):
        import payout_fakes
        self.world = payout_fakes.World()
        self.addCleanup(self.world.uninstall)
        metrics.LOCAL.clear()
        self.addCleanup(metrics.LOCAL.clear)
        self.fakes = payout_fakes

    def published(self, function: str) -> list[dict]:
        return [d for d in metrics.read_lines(__import__("json").dumps(d) for d in metrics.LOCAL)
                if d.get("Function") == function]

    def test_a_payout_run_publishes_what_it_paid_and_held(self):
        self.world.merchant("mer-example", accounts=["example-main"])
        self.world.merchant("mer-devshop", accounts=["devshop-main"])
        self.world.balance("example-main.payable", 5000)
        self.world.balance("devshop-main.payable", 700)
        self.world.hold("hold-test-1", "mer-devshop")
        handler = self.fakes.payouts_handler()
        with mock.patch.object(timeutil, "utc_today", return_value=dt.date(2027, 4, 19)):
            handler.lambda_handler({"schedule": "weekly"}, None)
        [document] = self.published("ll-payouts")
        self.assertEqual((document["Schedule"], document["PayoutsSent"], document["MerchantsHeld"]), ("weekly", 1, 1))

    def test_a_named_run_is_on_demand(self):
        self.world.merchant("mer-example", accounts=["example-main"])
        self.fakes.payouts_handler().lambda_handler({"run_id": "manual-1", "merchants": ["mer-example"]}, None)
        self.assertEqual(self.published("ll-payouts")[0]["Schedule"], "on_demand")

    def test_an_unreadable_bank_file_is_counted_unused(self):
        self.world.s3.put_object(Bucket="ll-bank-inbound", Key="bank/returns/2027-04-20.txt", Body=b"\xff\xfe\x00")
        self.fakes.returns_handler().lambda_handler({"action": "reprocess", "key": "bank/returns/2027-04-20.txt"}, None)
        [document] = self.published("ll-payout-returns")
        self.assertEqual((document["BankFilesRead"], document["BankFilesUnused"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
