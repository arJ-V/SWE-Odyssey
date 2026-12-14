import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import console_terms_history, terms  # noqa: E402

AUDIT = [
    {"actor": "sales-ops", "subject": "terms:mer-example", "action": "terms.create", "at": "2027-06-02T11:20:00Z",
     "detail": {"version": 1}},
    {"actor": "sales-ops", "subject": "terms:mer-example", "action": "terms.update", "at": "2027-06-02T16:45:00Z",
     "detail": {"version": 2, "fields": ["fee_bps", "fee_min"]}},
    {"actor": "legal", "subject": "terms:mer-example", "action": "terms.clauses", "at": "2027-06-03T11:00:00Z",
     "detail": {"version": 3, "clauses": ["notice_period_days"]}},
    {"actor": "finance-ops", "subject": "terms:mer-example", "action": "terms.update", "at": "2028-01-10T09:00:00Z",
     "detail": {"version": 4, "fields": ["fee_bps"]}},
]


def row(**changes):
    out = dict(terms.defaults(), merchant_id="mer-example", version=4, updated_by="finance-ops",
               updated_at="2028-01-10T09:00:00Z", contract={"msa": "MSA-EXAMPLE-1", "clauses": {"notice_period_days": "60"}})
    out.update(changes)
    return out


class TermsHistoryTest(unittest.TestCase):
    def test_every_standard_field_then_the_rest(self):
        fields = console_terms_history.structured_fields(row(payout_rail="bank"))
        self.assertEqual(fields[:len(terms.defaults())], list(terms.defaults()))
        self.assertEqual(fields[len(terms.defaults()):], ["payout_rail"])
        self.assertNotIn("contract", fields)

    def test_a_field_the_standard_terms_gain_is_listed_for_every_merchant(self):
        original, written_before = terms.defaults, row()
        terms.defaults = lambda: dict(original(), new_structured_field="merchant")
        try:
            view = {line["field"]: line for line in console_terms_history.fields_view(written_before, [])}
        finally:
            terms.defaults = original
        self.assertEqual(view["new_structured_field"]["state"], "missing")

    def test_fields_view(self):
        changes = console_terms_history.timeline(AUDIT)
        view = {line["field"]: line for line in console_terms_history.fields_view(row(fee_bps=110, fee_min=25), changes)}
        self.assertEqual(view["fee_bps"]["state"], "contracted")
        self.assertEqual(view["fee_bps"]["set_in"]["version"], 4)
        self.assertEqual(view["fee_min"]["set_in"]["version"], 2)
        self.assertEqual(view["dispute_fee"]["state"], "standard")
        self.assertEqual(view["dispute_fee"]["set_in"]["version"], 1)

    def test_timeline_and_clauses(self):
        changes = console_terms_history.timeline(list(reversed(AUDIT)) + [
            {"actor": "risk", "subject": "hold:hold_x", "action": "hold.placed", "at": "2028-01-01T00:00:00Z"}])
        self.assertEqual([c["version"] for c in changes], [1, 2, 3, 4])
        self.assertEqual(console_terms_history.clause_changes(changes),
                         [{"version": 3, "at": "2027-06-03T11:00:00Z", "by": "legal", "clauses": ["notice_period_days"]}])
        self.assertEqual([c["version"] for c in console_terms_history.changed_between(changes, "2028-01-01")], [4])

    def test_version_check(self):
        changes = console_terms_history.timeline(AUDIT)
        self.assertEqual(console_terms_history.check_versions(row(), changes), [])
        self.assertEqual(console_terms_history.check_versions(row(version=5), changes),
                         ["no audit entry for version(s) 5"])
        self.assertEqual(console_terms_history.check_versions(row(version=3), changes),
                         ["the audit records version 4, the row is at 3"])


if __name__ == "__main__":
    unittest.main()
