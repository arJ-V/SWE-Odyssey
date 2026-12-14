"""contracts/report_columns.yaml and the files the reports write: columns, amounts, and no payer anywhere."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finance_fakes  # noqa: E402
import report_files  # noqa: E402
from common import journal, registry, yamlish  # noqa: E402

REGISTRY = finance_fakes.REPO / "contracts" / "report_columns.yaml"


class RegistryTest(unittest.TestCase):
    def test_reads_the_same_everywhere(self):
        text = REGISTRY.read_text()
        self.assertEqual(yamlish.loads(text), yaml.safe_load(text))

    def test_every_report_has_a_file_and_columns(self):
        reports = report_files.spec()["reports"]
        self.assertEqual(sorted(reports), ["gl_differences", "journal_by_type", "merchant_balances", "platform_balances",
                                           "settlement", "settlement_entries", "trial_balance"])
        files = [definition["file"] for definition in reports.values()]
        self.assertEqual(len(files), len(set(files)))
        for name in reports:
            columns = report_files.columns(name, settled_types=["capture"])
            self.assertTrue(columns, name)
            self.assertEqual(len({c["key"] for c in columns}), len(columns), name)

    def test_every_named_gl_account_is_one_the_mapping_uses(self):
        self.assertTrue(set(report_files.gl_names()) <= set(journal.gl_accounts_used()))
        # (an account the mapping uses without a name is printed with a warning: test_trial_balance)

    def test_a_payer_column_is_refused(self):
        spec = json.loads(json.dumps(report_files.spec()))
        spec["reports"]["settlement_entries"]["columns"].append({"key": "payer_ref", "heading": "payer"})
        with mock.patch.object(report_files, "spec", return_value=spec):
            with self.assertRaises(report_files.SpecError) as caught:
                report_files.columns("settlement_entries")
        self.assertIn("payer_ref", str(caught.exception))
        self.assertTrue(report_files.withheld("payer_fingerprint"))
        self.assertTrue(report_files.withheld("payer_ref_enc"))
        self.assertFalse(report_files.withheld("txn_ref"))

    def test_an_unknown_report(self):
        with self.assertRaises(report_files.SpecError):
            report_files.columns("profit_and_loss")

    def test_per_type_columns_need_the_types(self):
        with self.assertRaises(report_files.SpecError):
            report_files.columns("settlement")


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        finance_fakes.dev_day(self.world, "2027-04-13")
        handler = finance_fakes.finance_handler()
        handler.lambda_handler({"day": "2027-04-12"}, None)
        handler.lambda_handler({"day": "2027-04-13"}, None)

    def test_amounts_are_decimal_in_csv_and_minor_units_in_json(self):
        text = self.world.s3.text("ll-finance-exports", "reports/2027-04-13/trial-balance.csv")
        self.assertEqual(text.splitlines()[0], "gl_account,name,currency,debit,credit,net_debit,lines")
        self.assertIn("1010,bank,USD,0.00,60.00,-60.00,1", text.splitlines())
        document = self.world.report_json("reports/2027-04-13/trial-balance.json")
        bank = next(row for row in document["rows"] if row["gl_account"] == "1010")
        self.assertEqual(bank["credit"], 6000)

    def test_no_file_carries_a_payer(self):
        self.assertTrue(self.world.report_keys())
        for key in self.world.report_keys():
            text = self.world.s3.text("ll-finance-exports", key)
            self.assertNotIn("pyr_example", text, key)
            self.assertNotIn("payer", text, key)

    def test_clean_strips_withheld_names_at_any_depth(self):
        self.assertEqual(report_files.clean({"a": 1, "payer_ref": "x", "rows": [{"payer_fingerprint": "y", "b": 2}]}),
                         {"a": 1, "rows": [{"b": 2}]})

    def test_listing(self):
        keys = report_files.listing("2027-04-13")
        self.assertEqual(len(keys), 11)
        self.assertTrue(all(key.startswith("reports/2027-04-13/") for key in keys))
        self.assertEqual(report_files.listing("2027-04-20"), [])

    def test_load(self):
        self.assertEqual(report_files.load("2027-04-13", "settlement")["day"], "2027-04-13")
        self.assertIsNone(report_files.load("2027-04-20", "settlement"))

    def test_the_registry_is_packaged_with_the_function(self):
        self.assertEqual(registry.path("report_columns.yaml"), REGISTRY)


if __name__ == "__main__":
    unittest.main()
