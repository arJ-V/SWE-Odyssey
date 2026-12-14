"""The console's mvctl commands, end to end against the AdminAPI's code over the fakes, and the hook
in bin/mvctl that hands them their arguments."""

import contextlib
import importlib.machinery
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tests.console import console_env  # noqa: E402
from tools.console import _api, _show, contracts, keys, tenants, watermarks  # noqa: E402


class InProcess:
    """A transport for _api.Client that runs the AdminAPI's handler in this process."""

    def __init__(self, handler):
        self.handler, self.requests = handler, []
        self.routes = [(method, template, re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", template) + "$"))
                       for method, template in handler.ROUTES]

    def __call__(self, method, route, body, params, headers):
        self.requests.append((method, route, body))
        for wanted, template, pattern in self.routes:
            match = pattern.match(route)
            if wanted == method and match:
                from urllib.parse import unquote
                event = console_env.event(method, template, params={k: unquote(v) for k, v in match.groupdict().items()},
                                          body=body, operator=headers["X-Operator"], query=params or None)
                response = self.handler.handler(event, None)
                return response["statusCode"], json.loads(response["body"])
        return 403, {"message": "Missing Authentication Token"}


def run(module, *argv, client):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = module.main(list(argv), client=client)
        except SystemExit as exc:
            status = exc.code
    return status, out.getvalue(), err.getvalue()


class Commands(unittest.TestCase):
    def setUp(self):
        self.dynamo, self.s3, self.kms = console_env.install()
        self.transport = InProcess(console_env.load_admin())
        self.client = _api.Client(transport=self.transport, who="ana@desk")
        console_env.tenant(self.dynamo, "t-acme", quota_bytes=512 * 1024 * 1024, used_bytes=1024)

    def tearDown(self):
        console_env.unload()
        console_env.uninstall()

    def record(self, tenant_id="t-acme"):
        return next(t for t in self.dynamo.items("tenants") if t["tenant_id"] == tenant_id)

    def test_create_and_quota(self):
        status, out, err = run(tenants, "tenants", "create", "t-newco", "--name", "NewCo", "--plan", "team",
                               "--reason", "contract signed", client=self.client)
        self.assertEqual(status, 0, err)
        self.assertIn("created on plan team with a quota of 512.0 MiB", out)
        status, out, err = run(tenants, "tenants", "set-quota", "t-newco", "--quota", "2GiB", "--reason", "upsell",
                               client=self.client)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.record("t-newco")["quota_bytes"], 2 * 1024 ** 3)
        put = [r for r in self.transport.requests if r[0] == "PUT"][-1]
        self.assertEqual(put[2]["expect"], 512 * 1024 * 1024)

    def test_refusal_is_a_message_and_status_one(self):
        status, out, err = run(tenants, "tenants", "set-quota", "t-acme", "--quota", "512", "--reason", "shrink",
                               client=self.client)
        self.assertEqual(status, 1)
        self.assertIn("quota_below_usage (409)", err)

    def test_contract_set_sends_what_it_saw(self):
        status, out, err = run(contracts, "contracts", "set", "t-acme", "payment_terms", "--text", "net 45",
                               "--reason", "agreed", client=self.client)
        self.assertEqual(status, 0, err)
        self.assertIn("payment_terms added", out)
        put = [r for r in self.transport.requests if r[0] == "PUT"][-1]
        self.assertIsNone(put[2]["expect"])
        status, out, err = run(contracts, "contracts", "set", "t-acme", "payment_terms", "--text", "net 30",
                               "--reason", "renewal", client=self.client)
        self.assertIn("was: net 45", out)
        self.assertEqual(self.record()["contract"]["clauses"], {"payment_terms": "net 30"})

    def test_contract_from_a_file_keeps_its_text(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
            handle.write("Two  spaces, kept; one final newline dropped\n")
        status, out, err = run(contracts, "contracts", "set", "t-acme", "notes", "--file", handle.name,
                               "--reason", "from the signed PDF", client=self.client)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.record()["contract"]["clauses"]["notes"], "Two  spaces, kept; one final newline dropped")

    def test_contract_show_and_history(self):
        run(contracts, "contracts", "set", "t-acme", "payment_terms", "--text", "net 45", "--reason", "agreed",
            client=self.client)
        run(contracts, "contracts", "signed", "t-acme", "2026-10-01", "--reason", "countersigned", client=self.client)
        status, out, _ = run(contracts, "contracts", "show", "t-acme", client=self.client)
        self.assertIn("signed 2026-10-01", out)
        self.assertIn("payment_terms: net 45", out)
        status, out, _ = run(contracts, "contracts", "history", "t-acme", "--clause", "payment_terms", client=self.client)
        self.assertIn("ana@desk  contract.clause.add", out)
        self.assertNotIn("contract.signed", out)

    def test_remove_of_a_missing_clause(self):
        status, out, err = run(contracts, "contracts", "remove", "t-acme", "nothing", "--reason", "cleanup",
                               client=self.client)
        self.assertEqual(status, 1)
        self.assertIn("has no clause nothing", err)

    def test_keys(self):
        self.kms.add("alias/mv-tenant-acme", "k-1")
        status, out, err = run(keys, "keys", "register", "t-acme", "alias/mv-tenant-acme", "--reason", "contract",
                               client=self.client)
        self.assertEqual(status, 0, err)
        status, out, _ = run(keys, "keys", "list", client=self.client)
        self.assertIn("t-acme  alias/mv-tenant-acme  k-1", out)

    def test_watermark_upload_use_and_show(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            handle.write(console_env.png())
        status, out, err = run(watermarks, "watermarks", "upload", "t-acme", handle.name, "--use", "--reason",
                               "new logo", client=self.client)
        self.assertEqual(status, 0, err)
        self.assertIn("watermark now points at it", out)
        status, out, _ = run(watermarks, "watermarks", "show", "t-acme", client=self.client)
        self.assertIn("bucket mv-branding", out)
        self.assertIn("sha256", out)
        status, out, _ = run(watermarks, "watermarks", "images", "t-acme", client=self.client)
        self.assertIn("in use", out)
        status, out, _ = run(watermarks, "watermarks", "clear", "t-acme", "--reason", "customer asked",
                             client=self.client)
        self.assertIn("watermark cleared", out)


class Sizes(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(_show.parse_size("1048576"), 1 << 20)
        self.assertEqual(_show.parse_size("512MiB"), 512 << 20)
        self.assertEqual(_show.parse_size("1.5 GiB"), 3 << 29)
        for bad in ("abc", "0", "-5MiB", "1.3B"):
            with self.assertRaises(ValueError):
                _show.parse_size(bad)

    def test_show(self):
        self.assertEqual((_show.size(None), _show.size(1023), _show.size(1536)), ("-", "1023 B", "1.5 KiB"))


class Hook(unittest.TestCase):
    """bin/mvctl offers its arguments to tools/console/ before its own parser runs."""

    @classmethod
    def setUpClass(cls):
        loader = importlib.machinery.SourceFileLoader("mvctl_under_test", str(REPO / "bin" / "mvctl"))
        cls.mvctl = loader.load_module()

    def test_mvctl_keeps_its_own_commands(self):
        for argv in (["tenants", "list"], ["tenants", "show", "t-acme"], ["ls"], ["verify"], ["ops", "list"]):
            self.assertIsNone(self.mvctl.console(argv), argv)

    def test_console_commands_are_handed_over(self):
        seen = []
        with mock.patch.object(contracts, "main", lambda argv: seen.append(argv) or 0), \
                mock.patch.object(tenants, "main", lambda argv: seen.append(argv) or 0):
            self.assertEqual(self.mvctl.console(["contracts", "show", "t-acme"]), 0)
            self.assertEqual(self.mvctl.console(["tenants", "set-quota", "t-acme"]), 0)
        self.assertEqual(seen, [["contracts", "show", "t-acme"], ["tenants", "set-quota", "t-acme"]])

    def test_every_command_module_has_the_hook_interface(self):
        for path in sorted((REPO / "tools" / "console").glob("[a-z]*.py")):
            module = importlib.import_module(f"tools.console.{path.stem}")
            self.assertTrue(callable(module.handles) and callable(module.main), path.name)
            self.assertTrue(module.handles([module.COMMAND, module.ACTIONS[0]]), path.name)


if __name__ == "__main__":
    unittest.main()
