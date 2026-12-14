"""AdminAPI contract routes: clauses are free text, stored exactly, one at a time, with history."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.console import console_env  # noqa: E402
from tests.console.console_env import call  # noqa: E402

CLAUSE = "/tenants/{id}/contract/clauses/{name}"

# Wordings a contract may well contain. The console stores each byte for byte and reads none.
WORDINGS = [
    "Invoices in EUR; net 45 days from the invoice date",
    "Proxies kept for 10 years after the production wraps, then removed on request",
    "« Données hébergées dans l'UE » — no transfer outside the EU without written consent",
    "Support: next business day for P2, 4 hours for P1 (24/7)",
    "N/A until 2027-06-30; afterwards as the standard terms",
    "excluded",
    "100%",
]


class Contracts(unittest.TestCase):
    def setUp(self):
        self.dynamo, self.s3, self.kms = console_env.install()
        self.api = console_env.load_admin()
        console_env.tenant(self.dynamo, "t-bare")
        console_env.tenant(self.dynamo, "t-signed", contract={
            "signed": "2025-09-01", "clauses": {"payment_terms": WORDINGS[0], "residency": WORDINGS[2]}})

    def tearDown(self):
        console_env.unload()
        console_env.uninstall()

    def clauses(self, tenant_id):
        record = next(t for t in self.dynamo.items("tenants") if t["tenant_id"] == tenant_id)
        return (record.get("contract") or {}).get("clauses")

    def put(self, tenant_id, name, text, **extra):
        return call(self.api, "PUT", CLAUSE, params={"id": tenant_id, "name": name},
                    body=dict({"text": text, "reason": "agreed with the customer"}, **extra))

    def test_first_clause_creates_the_contract(self):
        status, body = self.put("t-bare", "payment_terms", WORDINGS[0])
        self.assertEqual(status, 200, body)
        self.assertEqual(self.clauses("t-bare"), {"payment_terms": WORDINGS[0]})
        status, body = call(self.api, "GET", "/tenants/{id}/contract", params={"id": "t-bare"})
        self.assertEqual(body, {"tenant_id": "t-bare", "signed": None, "clauses": {"payment_terms": WORDINGS[0]}})

    def test_wording_is_stored_exactly(self):
        for i, text in enumerate(WORDINGS):
            status, body = self.put("t-bare", f"clause_{i}", text)
            self.assertEqual(status, 200, (text, body))
        self.assertEqual(self.clauses("t-bare"), {f"clause_{i}": text for i, text in enumerate(WORDINGS)})

    def test_changing_one_clause_leaves_the_others_byte_for_byte(self):
        before = self.clauses("t-signed")
        status, _ = self.put("t-signed", "payment_terms", "Invoices in EUR; net 30 days")
        self.assertEqual(status, 200)
        after = self.clauses("t-signed")
        self.assertEqual(after["residency"], before["residency"])
        [request] = [c[1] for c in self.dynamo.calls if c[0] == "transact_write_items"]
        update = request["TransactItems"][0]["Update"]
        self.assertEqual(sorted(update["ExpressionAttributeNames"].values()),
                         ["clauses", "contract", "payment_terms", "tenant_id"])

    def test_wording_that_would_not_read_back_the_same_is_refused(self):
        for text in (" leading", "trailing ", "two\nparagraphs", "tab\there", "", "x" * 4001):
            status, body = self.put("t-signed", "payment_terms", text)
            self.assertEqual((status, body["error"]), (400, "bad_clause_text"), repr(text))
        self.assertEqual(self.clauses("t-signed")["payment_terms"], WORDINGS[0])

    def test_clause_names_are_identifiers(self):
        for name in ("Invoicing", "1st", "with-dash", "x" * 65):
            status, body = self.put("t-signed", name, "text")
            self.assertEqual((status, body["error"]), (400, "bad_clause_name"), name)

    def test_expectation_guards_concurrent_edits(self):
        status, body = self.put("t-signed", "payment_terms", "net 30", expect="something else")
        self.assertEqual((status, body["error"]), (409, "stale"))
        status, body = self.put("t-signed", "new_clause", "text", expect="it was there")
        self.assertEqual((status, body["error"]), (409, "stale"))
        status, _ = self.put("t-signed", "payment_terms", "net 30", expect=WORDINGS[0])
        self.assertEqual(status, 200)
        status, _ = self.put("t-signed", "fresh", "text", expect=None)
        self.assertEqual(status, 200)

    def test_remove(self):
        status, body = call(self.api, "DELETE", CLAUSE, params={"id": "t-signed", "name": "residency"},
                            body={"reason": "renewed without it"})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.clauses("t-signed"), {"payment_terms": WORDINGS[0]})
        status, body = call(self.api, "DELETE", CLAUSE, params={"id": "t-signed", "name": "residency"},
                            body={"reason": "again"})
        self.assertEqual((status, body["error"]), (404, "unknown_clause"))

    def test_signed_date(self):
        status, _ = call(self.api, "PUT", "/tenants/{id}/contract/signed", params={"id": "t-bare"},
                         body={"signed": "2026-11-30", "reason": "countersigned"})
        self.assertEqual(status, 200)
        record = next(t for t in self.dynamo.items("tenants") if t["tenant_id"] == "t-bare")
        self.assertEqual(record["contract"], {"signed": "2026-11-30", "clauses": {}})
        for bad in ("2026-13-01", "30.11.2026", "2026-1-5"):
            status, body = call(self.api, "PUT", "/tenants/{id}/contract/signed", params={"id": "t-bare"},
                                body={"signed": bad, "reason": "typo"})
            self.assertEqual((status, body["error"]), (400, "bad_date"), bad)

    def test_history_of_one_clause(self):
        self.put("t-signed", "payment_terms", "net 30")
        self.put("t-signed", "residency", "EU only")
        self.put("t-signed", "payment_terms", "net 60")
        status, body = call(self.api, "GET", "/tenants/{id}/history", params={"id": "t-signed"},
                            query={"attribute": "contract.clauses.payment_terms"})
        self.assertEqual(status, 200)
        self.assertEqual([(e["changes"][0]["before"]["value"], e["changes"][0]["after"]["value"]) for e in body["entries"]],
                         [("net 30", "net 60"), (WORDINGS[0], "net 30")])

    def test_first_clause_shows_in_the_clause_history(self):
        self.put("t-bare", "payment_terms", "net 30")
        status, body = call(self.api, "GET", "/tenants/{id}/history", params={"id": "t-bare"},
                            query={"attribute": "contract.clauses.payment_terms"})
        self.assertEqual(len(body["entries"]), 1)
        self.assertEqual(body["entries"][0]["changes"][0]["path"], "contract")


if __name__ == "__main__":
    unittest.main()
