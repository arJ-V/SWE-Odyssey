"""Small library modules: timeutil, http, fees, faults, maintenance requests, accounts and registry."""

import base64
import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from botocore.exceptions import ClientError

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests" / "payouts"))

import payout_fakes  # noqa: E402
from common import accounts, faults, fees, http, maintenance, registry, settings, timeutil  # noqa: E402


class TimeutilTest(unittest.TestCase):
    def test_round_trip(self):
        moment = timeutil.parse_iso("2027-04-13T23:59:58Z")
        self.assertEqual(moment.tzinfo, dt.timezone.utc)
        self.assertEqual(timeutil.iso_of(moment), "2027-04-13T23:59:58Z")
        self.assertEqual(timeutil.epoch_of("1970-01-01T00:01:40Z"), 100)

    def test_other_zones_are_written_in_utc(self):
        tokyo = dt.timezone(dt.timedelta(hours=9))
        self.assertEqual(timeutil.iso_of(dt.datetime(2027, 4, 14, 0, 30, tzinfo=tokyo)), "2027-04-13T15:30:00Z")

    def test_only_the_house_format_parses(self):
        for text in ("2027-04-13T10:00:00", "2027-04-13 10:00:00Z", "2027-04-13T10:00:00.123Z", "2027-04-13"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                timeutil.parse_iso(text)

    def test_now_is_in_the_house_format(self):
        self.assertRegex(timeutil.now_iso(), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(timeutil.utc_today(), dt.datetime.now(dt.timezone.utc).date())


class HttpTest(unittest.TestCase):
    def test_response_is_compact_sorted_json(self):
        answer = http.response(409, {"z": 1, "a": {"b": 2}})
        self.assertEqual(answer["statusCode"], 409)
        self.assertEqual(answer["headers"], {"Content-Type": "application/json"})
        self.assertEqual(answer["body"], '{"a":{"b":2},"z":1}')

    def test_bodies(self):
        self.assertEqual(http.json_body({"body": '{"amount": 5}'}), {"amount": 5})
        encoded = base64.b64encode(json.dumps({"x": "é"}).encode()).decode()
        self.assertEqual(http.json_body({"body": encoded, "isBase64Encoded": True}), {"x": "é"})
        for body in ("[1, 2]", "3", "null", ""):
            with self.subTest(body=body), self.assertRaises(ValueError):
                http.json_body({"body": body})
        with self.assertRaises(ValueError):
            http.json_body({"body": "{not json"})


class FeesTest(unittest.TestCase):
    def test_basis_points_minimum_and_cap(self):
        self.assertEqual(fees.fee_for(10000, {"fee_bps": 290}), 290)
        self.assertEqual(fees.fee_for(1000, {"fee_bps": 290, "fee_min": 30}), 30)
        self.assertEqual(fees.fee_for(1000000, {"fee_bps": 290, "fee_cap": 2500}), 2500)
        self.assertEqual(fees.fee_for(10000, {}), 0)

    def test_the_fee_never_exceeds_the_payment(self):
        self.assertEqual(fees.fee_for(20, {"fee_bps": 290, "fee_min": 30}), 20)
        self.assertEqual(fees.fee_for(0, {"fee_bps": 290, "fee_min": 30}), 0)

    def test_a_cap_of_zero_is_a_cap(self):
        self.assertEqual(fees.fee_for(10000, {"fee_bps": 290, "fee_cap": 0}), 0)


class FakeSSM:
    def __init__(self):
        self.values = {}

    def get_parameter(self, Name, WithDecryption=False):
        if Name not in self.values:
            raise ClientError({"Error": {"Code": "ParameterNotFound", "Message": Name}}, "GetParameter")
        return {"Parameter": {"Name": Name, "Value": self.values[Name]}}

    def put_parameter(self, Name, Value, Type="String", Overwrite=False):
        self.values[Name] = Value


class FaultsTest(unittest.TestCase):
    def setUp(self):
        self.world = payout_fakes.World()
        self.addCleanup(self.world.uninstall)
        self.ssm = FakeSSM()
        from common import aws
        aws._clients["ssm"] = self.ssm
        self.name = faults.parameter_name("ledger_write")

    def describe(self, spec):
        self.ssm.values[self.name] = spec if isinstance(spec, str) else json.dumps(spec)
        settings._recent.clear()

    def test_nothing_without_a_fault(self):
        faults.checkpoint("ledger_write", ["example-main.pending"])

    def test_a_counted_fault_raises_that_many_times(self):
        self.describe({"account_id": "example-main.pending", "remaining": 2})
        for _ in range(2):
            with self.assertRaises(faults.InjectedFault):
                faults.checkpoint("ledger_write", ["example-main.pending", "example-main.fees"])
        faults.checkpoint("ledger_write", ["example-main.pending"])
        self.assertEqual(json.loads(self.ssm.values[self.name])["remaining"], 0)

    def test_a_fault_applies_only_to_its_account(self):
        self.describe({"account_id": "example-main.pending", "remaining": 5})
        faults.checkpoint("ledger_write", ["devshop-main.pending"])
        self.assertEqual(json.loads(self.ssm.values[self.name])["remaining"], 5)

    def test_delays_are_capped(self):
        self.describe({"account_id": "example-main.pending", "delay_ms": 60000})
        with mock.patch("time.sleep") as sleep:
            faults.checkpoint("ledger_write", ["example-main.pending"])
        sleep.assert_called_once_with(faults.MAX_DELAY_MS / 1000)

    def test_an_unreadable_description_does_nothing(self):
        for spec in ("{oops", "[1]", json.dumps({"remaining": 2})):
            with self.subTest(spec=spec):
                self.describe(spec)
                faults.checkpoint("ledger_write", ["example-main.pending"])


class MaintenanceRequestTest(unittest.TestCase):
    def setUp(self):
        self.world = payout_fakes.World()
        self.addCleanup(self.world.uninstall)

    def test_a_request_is_a_maintenance_posting(self):
        request = maintenance.request("annotate", merchant_id="mer-example", account_id="example-main",
                                      client_ref="note-1", entries=["cap_1:1"], note="checked")
        self.assertEqual((request["txn_type"], request["operation"], request["client_ref"]), ("maintenance", "annotate", "note-1"))
        self.assertTrue(request["txn_ref"].startswith("mnt_"))
        self.assertEqual((request["entries"], request["note"]), (["cap_1:1"], "checked"))
        timeutil.parse_iso(request["accepted_at"])

    def test_submit_groups_by_account_and_keeps_the_identity(self):
        requests = [maintenance.request("annotate", merchant_id="mer-example", account_id=account, client_ref=f"note-{n}")
                    for n, account in enumerate(("example-main", "example-eu"))]
        self.assertEqual(maintenance.submit(requests), [r["txn_ref"] for r in requests])
        sent = self.world.maintenance_requests()
        self.assertEqual([m["_attributes"]["MessageGroupId"] for m in sent], ["example-main", "example-eu"])
        self.assertEqual([m["_attributes"]["MessageDeduplicationId"] for m in sent],
                         ["mer-example:note-0", "mer-example:note-1"])
        self.assertEqual({m["_queue"] for m in sent}, {settings.POSTING_QUEUE})


class AccountsRegistryTest(unittest.TestCase):
    def test_every_role_has_a_ledger_account(self):
        roles = accounts.roles()
        self.assertIn("merchant_pending", roles)
        family = accounts.family("example-main")
        self.assertEqual(set(family), set(roles))
        for role, ledger_account in family.items():
            self.assertEqual(accounts.split(ledger_account), ("example-main", roles[role]))
            self.assertEqual(accounts.role_of(ledger_account), role)
            self.assertEqual(accounts.ledger_account("example-main", role), ledger_account)

    def test_suffixes_are_distinct(self):
        suffixes = list(accounts.roles().values())
        self.assertEqual(len(suffixes), len(set(suffixes)))

    def test_ids(self):
        for good in ("mer-example", "example-main", "abc"):
            self.assertTrue(accounts.valid_id(good), good)
        for bad in ("ab", "Example-main", "-example", "example.main", "a" * 41, None, 7):
            self.assertFalse(accounts.valid_id(bad), bad)
        self.assertIsNone(accounts.role_of("example-main.unknown"))
        self.assertTrue(accounts.is_platform(accounts.platform_account("treasury")))
        self.assertFalse(accounts.is_platform("platformer-main.pending"))

    def test_registry_errors_name_the_file(self):
        with self.assertRaises(registry.RegistryError) as raised:
            registry.load_yaml("no_such_registry.yaml")
        self.assertIn("contracts/no_such_registry.yaml", str(raised.exception))
        with self.assertRaises(registry.RegistryError):
            registry.load_json("no_such_schema.json")

    def test_every_registry_in_contracts_reads(self):
        for path in sorted(registry.CONTRACTS.rglob("*")):
            if " 2" in path.name or "checks" in path.parts or not path.is_file():
                continue
            relative = path.relative_to(registry.CONTRACTS).as_posix()
            with self.subTest(file=relative):
                if path.suffix == ".yaml":
                    self.assertIsNotNone(registry.load_yaml(relative))
                elif path.suffix == ".json":
                    self.assertIsInstance(registry.load_json(relative), dict)


if __name__ == "__main__":
    unittest.main()
