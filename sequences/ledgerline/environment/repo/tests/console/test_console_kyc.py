import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import console_fakes  # noqa: E402
from common import console_kyc, settings  # noqa: E402

TODAY = dt.date(2028, 3, 2)
SALES_DOCUMENTS = [{"kind": "company_registration", "received_on": "2028-02-20"},
                   {"kind": "director_identity", "received_on": "2028-02-20", "expires_on": "2029-01-31"},
                   {"kind": "bank_account", "received_on": "2028-02-21"}]


def verified(expires_on: str, status: str = "active") -> dict:
    return {"merchant_id": "mer-example", "name": "Example", "status": status,
            "kyc": {"state": "verified", "expires_on": expires_on}}


class StatesTest(unittest.TestCase):
    def test_no_review_recorded(self):
        merchant = {"merchant_id": "mer-example"}
        self.assertEqual(console_kyc.effective_state(merchant, TODAY), "unrecorded")
        self.assertIsNone(console_kyc.blocks(merchant, TODAY))

    def test_expiry_is_derived_not_stored(self):
        self.assertEqual(console_kyc.effective_state(verified("2028-03-02"), TODAY), "verified")
        self.assertEqual(console_kyc.effective_state(verified("2028-03-01"), TODAY), "expired")
        self.assertIn("expired on 2028-03-01", console_kyc.blocks(verified("2028-03-01"), TODAY))

    def test_rejected_blocks(self):
        self.assertIn("rejected", console_kyc.blocks({"kyc": {"state": "rejected"}}, TODAY))

    def test_transitions_and_teams(self):
        console_kyc.check_transition({}, "requested", "onboarding")
        with self.assertRaises(console_kyc.Refused) as refused:
            console_kyc.check_transition({}, "verified", "risk")
        self.assertEqual(refused.exception.code, "wrong_state")
        with self.assertRaises(console_kyc.Refused) as refused:
            console_kyc.check_transition({"kyc": {"state": "in_review"}}, "verified", "onboarding")
        self.assertEqual(refused.exception.status, 403)
        console_kyc.check_transition({"kyc": {"state": "in_review"}}, "verified", "risk")

    def test_documents_by_channel(self):
        self.assertEqual(len(console_kyc.check_documents(SALES_DOCUMENTS, "sales")), 3)
        with self.assertRaises(console_kyc.Refused) as refused:
            console_kyc.check_documents(SALES_DOCUMENTS, "self_serve")
        self.assertIn("proof_of_address", refused.exception.detail)
        with self.assertRaises(console_kyc.Refused):
            console_kyc.check_documents([{"kind": "passport", "received_on": "2028-02-20"}], "sales")
        with self.assertRaises(console_kyc.Refused):
            console_kyc.check_documents([dict(SALES_DOCUMENTS[0], received_on="20/02/2026")] + SALES_DOCUMENTS[1:], "sales")

    def test_expiry_is_the_sooner_of_three_years_and_a_document(self):
        self.assertEqual(console_kyc.expiry(SALES_DOCUMENTS, dt.date(2028, 3, 2)), dt.date(2029, 1, 31))
        self.assertEqual(console_kyc.expiry(SALES_DOCUMENTS[:1], dt.date(2028, 3, 2)), dt.date(2031, 3, 2))

    def test_due_queue(self):
        merchants = [dict(verified("2028-04-10"), merchant_id="mer-soon"), dict(verified("2028-02-01"), merchant_id="mer-late"),
                     dict(verified("2029-06-01"), merchant_id="mer-fine"),
                     dict(verified("2028-02-01", status="closed"), merchant_id="mer-gone")]
        due = console_kyc.due(merchants, TODAY, 60)
        self.assertEqual([(row["merchant_id"], row["state"]) for row in due], [("mer-late", "expired"), ("mer-soon", "verified")])
        self.assertEqual(console_kyc.summary(merchants + [{"merchant_id": "mer-new"}], TODAY),
                         {"expired": 1, "unrecorded": 1, "verified": 2})


class ReviewJobsTest(unittest.TestCase):
    def setUp(self):
        self.world = console_fakes.World()
        self.world.merchant("mer-example", accounts=["example-main"], channel="sales")
        self.world.terms("mer-example")

    def tearDown(self):
        self.world.uninstall()

    def move(self, to, operator, **body):
        return self.world.job("kyc.move", dict({"merchant_id": "mer-example", "to": to}, **body), operator)

    def test_a_review_from_request_to_verified(self):
        self.assertEqual(self.move("requested", "onboarding")["status"], 200)
        answer = self.move("submitted", "onboarding", documents=SALES_DOCUMENTS)
        self.assertEqual(answer["status"], 200, answer)
        self.assertEqual(self.move("in_review", "risk")["status"], 200)
        answer = self.move("verified", "risk", note="documents match the registry")
        self.assertEqual(answer["body"]["kyc"]["expires_on"], "2029-01-31")
        stored = self.world.stored(settings.MERCHANTS_TABLE, "mer-example")
        self.assertEqual([step["to"] for step in stored["kyc"]["history"]], ["requested", "submitted", "in_review", "verified"])
        self.assertEqual(stored["record_version"], 4)
        actions = [row["action"] for row in self.world.audit_of("merchant:mer-example")]
        self.assertEqual(actions, ["kyc.requested", "kyc.submitted", "kyc.in_review", "kyc.verified"])

    def test_sending_a_review_back_needs_a_note(self):
        self.move("requested", "onboarding")
        self.move("submitted", "onboarding", documents=SALES_DOCUMENTS)
        self.move("in_review", "risk")
        answer = self.move("rejected", "risk")
        self.assertEqual((answer["status"], answer["body"]["error"]), (400, "invalid_request"))
        answer = self.move("rejected", "risk", note="registration does not name the director")
        self.assertEqual(answer["body"]["state"], "rejected")

    def test_wrong_moves_are_refused(self):
        answer = self.move("verified", "risk")
        self.assertEqual(answer["body"]["error"], "wrong_state")
        answer = self.move("expired", "risk")
        self.assertEqual(answer["status"], 400)
        self.move("requested", "onboarding")
        answer = self.move("submitted", "onboarding", documents=SALES_DOCUMENTS[:1])
        self.assertEqual(answer["body"]["error"], "documents_missing")

    def test_a_rejected_review_blocks_reinstatement(self):
        self.world.merchant("mer-example", accounts=["example-main"], status="suspended",
                            suspension={"by": "risk", "at": "2028-01-02T10:00:00Z", "reason": "x"},
                            kyc={"state": "rejected", "history": []})
        answer = self.world.job("merchant.reinstate", {"merchant_id": "mer-example",
                                                       "reason": "investigation closed without findings"}, "risk")
        self.assertEqual((answer["status"], answer["body"]["error"]), (409, "kyc_blocks"))


if __name__ == "__main__":
    unittest.main()
