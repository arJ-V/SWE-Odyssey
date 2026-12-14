"""ledgerline_client.Client: captures and refunds, and retries that keep the request (clients/python)."""

from __future__ import annotations

import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sdk_fakes import FakeApi  # noqa: E402

from ledgerline_client import ApiError, Client  # noqa: E402

BASE = "https://api.example/prod"


def client(api: FakeApi, **options) -> Client:
    options.setdefault("retries", 3)
    options.setdefault("backoff", 0.5)
    return Client(BASE, "mer-example", opener=api.open, sleep=api.sleep, **options)


class CaptureTest(unittest.TestCase):

    def test_a_lost_answer_is_retried_with_the_same_body(self):
        api = FakeApi("timeout", "reset", (202, {"status": "accepted", "capture_ref": "cap_2"}))
        made = client(api)
        made.capture("example-main", 900, payer_ref="card_1", client_ref="ord-2")
        self.assertEqual(len(api.requests), 3)
        self.assertEqual({r["raw"] for r in api.requests}, {api.requests[0]["raw"]})
        self.assertEqual(api.slept, [0.5, 1.0])
        self.assertEqual(made.attempts, 3)


    def test_client_errors_are_not_retried(self):
        api = FakeApi((422, {"error": "amount_out_of_range"}))
        with self.assertRaises(ApiError) as raised:
            client(api).capture("example-main", 10 ** 12, payer_ref="card_1", client_ref="ord-3")
        self.assertEqual((raised.exception.status, raised.exception.code, raised.exception.retryable),
                         (422, "amount_out_of_range", False))
        self.assertEqual(len(api.requests), 1)

    def test_every_attempt_failing_raises_the_last_failure(self):
        api = FakeApi((503, {"error": "busy"}))
        with self.assertRaises(ApiError) as raised:
            client(api, retries=2).capture("example-main", 5, payer_ref="card_1", client_ref="ord-4")
        self.assertEqual((raised.exception.status, len(api.requests)), (503, 3))
        api = FakeApi("timeout")
        with self.assertRaises(socket.timeout):
            client(api, retries=1).capture("example-main", 5, payer_ref="card_1", client_ref="ord-5")

    def test_retry_after_is_honoured_up_to_max_wait(self):
        api = FakeApi((429, {}, {"Retry-After": "4"}), (503, {}, {"Retry-After": "120"}), (202, {"status": "accepted"}))
        client(api, max_wait=30).capture("example-main", 5, payer_ref="card_1", client_ref="ord-6")
        self.assertEqual(api.slept, [4.0, 30])

    def test_the_grader_style_opener_still_works(self):
        """An opener called as opener(request, timeout=...), as in the documented example."""
        calls = []

        def opener(request, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                raise socket.timeout("timed out")
            return FakeApi((202, {"status": "accepted"})).open(request, timeout)
        made = Client(BASE, "mer-example", retries=2, backoff=0.0, opener=opener)
        self.assertEqual(made.capture("example-main", 61, payer_ref="card_1", client_ref="ord-7")["status"], "accepted")
        self.assertEqual(calls, [10.0, 10.0])


class RefundTest(unittest.TestCase):
    def test_refund_body_and_retries_keep_the_reference(self):
        api = FakeApi("timeout", (202, {"status": "accepted", "refund_ref": "rf_1"}))
        answer = client(api).refund("cap_1", 500, client_ref="rma-2291")
        self.assertEqual(answer["refund_ref"], "rf_1")
        self.assertEqual([r["url"] for r in api.requests], [f"{BASE}/refunds"] * 2)
        self.assertEqual(api.requests[0]["body"], {"merchant_id": "mer-example", "client_ref": "rma-2291",
                                                   "capture_ref": "cap_1", "amount": 500})
        self.assertEqual(api.requests[0]["raw"], api.requests[1]["raw"])

    def test_refund_over_the_capture(self):
        api = FakeApi((409, {"error": "refund_exceeds_capture"}))
        with self.assertRaises(ApiError) as raised:
            client(api).refund("cap_1", 99999, client_ref="rma-1")
        self.assertEqual(raised.exception.code, "refund_exceeds_capture")
        self.assertEqual(len(api.requests), 1)


if __name__ == "__main__":
    unittest.main()
