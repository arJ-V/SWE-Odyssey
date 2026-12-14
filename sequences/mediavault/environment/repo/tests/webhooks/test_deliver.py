"""Deliveries: signed, kept, retried with a backoff, dead-lettered after the last attempt, skipped for
endpoints that are gone or disabled; and the transport's refusals."""

from __future__ import annotations

import http.server
import json
import threading
import unittest

from tests.webhooks import webhooks_env as env

T0 = env.EPOCH


class Delivery(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        self.stack.tenant()
        self.endpoint, self.secret = self.stack.endpoint()
        record = env.asset(at=T0)
        self.stack.store(record)
        self.stack.batch(("MODIFY", record, T0))
        self.event = self.stack.events()[0]
        self.message = self.stack.sqs.bodies()[0]
        import signing
        self.signing = signing

    def tearDown(self):
        self.stack.close()

    def deliver(self, receiver, receive_count=1, message=None):
        return self.stack.deliver.handle(self.stack.queue_event(message or self.message, receive_count=receive_count),
                                         post=receiver, log=lambda *_: None)

    def attempts(self):
        return self.stack.entries("delivery#")

    def stored_endpoint(self):
        from common import webhook_store
        return webhook_store.endpoint(env.TENANT, self.endpoint["endpoint_id"])

    def test_a_delivery_is_the_stored_body_signed(self):
        receiver = env.Receiver(200)
        answer = self.deliver(receiver)
        self.assertEqual(answer["batchItemFailures"], [])
        (post,) = receiver.posts
        self.assertEqual(post["url"], self.endpoint["url"])
        self.assertEqual(post["body"], self.event["payload"].encode())
        headers = post["headers"]
        self.assertEqual(headers["MV-Webhook-Id"], self.event["event_id"])
        self.assertEqual(headers["MV-Webhook-Event"], "asset.ready")
        self.assertEqual(headers["MV-Webhook-Attempt"], "1")
        timestamp, _ = self.signing.parse(headers[self.signing.HEADER])
        self.assertTrue(self.signing.verify(self.secret, headers[self.signing.HEADER], post["body"], timestamp))
        self.assertFalse(self.signing.verify("whsec_other", headers[self.signing.HEADER], post["body"], timestamp))
        self.assertFalse(self.signing.verify(self.secret, headers[self.signing.HEADER], post["body"] + b" ", timestamp))
        self.assertFalse(self.signing.verify(self.secret, headers[self.signing.HEADER], post["body"], timestamp + 301))
        (attempt,) = self.attempts()
        self.assertEqual((attempt["outcome"], attempt["http_status"], attempt["attempt"]), ("delivered", 200, 1))
        self.assertNotIn(self.secret, repr(self.stack.dynamo.plain("webhooks")))

    def test_a_failure_is_offered_again_after_its_backoff(self):
        answer = self.deliver(env.Receiver(503), receive_count=2)
        self.assertEqual(len(answer["batchItemFailures"]), 1)
        (handle, seconds), = self.stack.sqs.hidden
        base = self.stack.queueing.BACKOFF_SEC[1]
        self.assertTrue(base <= seconds <= base + base // 10)
        (attempt,) = self.attempts()
        self.assertEqual((attempt["outcome"], attempt["http_status"], attempt["final"]), ("failed", 503, False))
        self.assertEqual(self.stored_endpoint()["consecutive_failures"], 1)
        self.deliver(env.Receiver(200), receive_count=3)
        self.assertEqual(self.stored_endpoint()["consecutive_failures"], 0)
        self.assertNotIn("failing_since", self.stored_endpoint())

    def test_the_last_attempt_goes_to_the_dead_letters_at_once(self):
        last = self.stack.queueing.MAX_ATTEMPTS
        self.deliver(env.Receiver(None), receive_count=last)
        self.assertEqual(self.stack.sqs.hidden[-1][1], 1)
        attempt = self.attempts()[-1]
        self.assertEqual((attempt["error"], attempt["final"]), ("connection: timeout", True))

    def test_backoff_grows_and_stays_within_what_sqs_allows(self):
        import random
        seconds = [self.stack.queueing.backoff(n, random.Random(1)) for n in range(1, 12)]
        self.assertEqual(seconds, sorted(seconds))
        self.assertLessEqual(max(seconds), self.stack.queueing.MAX_HIDDEN_SEC)

    def test_an_endpoint_failing_in_a_row_is_disabled(self):
        self.stack.deliver.DISABLE_AFTER, keep = 3, self.stack.deliver.DISABLE_AFTER
        try:
            for _ in range(3):
                self.deliver(env.Receiver(500))
        finally:
            self.stack.deliver.DISABLE_AFTER = keep
        stored = self.stored_endpoint()
        self.assertEqual(stored["status"], "disabled")
        self.assertIn("3 deliveries in a row failed", stored["disabled_reason"])
        receiver = env.Receiver(200)
        answer = self.deliver(receiver)
        self.assertEqual((answer["batchItemFailures"], receiver.posts), ([], []))
        self.assertEqual(self.attempts()[-1]["error"], "endpoint_disabled")

    def test_nothing_is_sent_to_a_deleted_endpoint_or_for_an_expired_event(self):
        from common import webhook_store
        receiver = env.Receiver(200)
        expired = dict(self.message, event_id="evt_000000000000aaaaaaaaaaaa")
        self.assertEqual(self.deliver(receiver, message=expired)["batchItemFailures"], [])
        self.assertEqual(self.attempts()[-1]["error"], "event_expired")
        webhook_store.delete_endpoint(env.TENANT, self.endpoint["endpoint_id"])
        self.assertEqual(self.deliver(receiver)["batchItemFailures"], [])
        self.assertEqual(receiver.posts, [])

    def test_our_own_failure_retries_without_counting_against_the_endpoint(self):
        self.stack.dynamo.fail_on["get_item:webhooks"] = RuntimeError("table unreachable")
        answer = self.deliver(env.Receiver(200))
        del self.stack.dynamo.fail_on["get_item:webhooks"]
        self.assertEqual(len(answer["batchItemFailures"]), 1)
        self.assertEqual(self.stack.sqs.hidden, [])
        self.assertEqual(self.stored_endpoint()["consecutive_failures"], 0)

    def test_a_rotated_secret_signs_beside_the_new_one_for_a_day(self):
        from common import webhook_store
        stored, new = webhook_store.rotate_secret(self.stored_endpoint())
        receiver = env.Receiver(200)
        self.deliver(receiver)
        header = receiver.posts[0]["headers"][self.signing.HEADER]
        timestamp, signatures = self.signing.parse(header)
        self.assertEqual(len(signatures), 2)
        self.assertEqual(signatures[0], self.signing.digest(new, timestamp, receiver.posts[0]["body"]))
        self.assertTrue(self.signing.verify(self.secret, header, receiver.posts[0]["body"], timestamp))
        later = stored["previous_until"]
        self.assertEqual(len(self.stack.deliver.secrets_of(stored, later)), 1)

    def test_a_secret_does_not_decrypt_for_another_endpoint(self):
        from common import webhook_store
        moved = dict(self.stored_endpoint(), endpoint_id="whk_0000000000000000")
        with self.assertRaises(Exception):
            webhook_store.unseal(moved)


class Transport(unittest.TestCase):
    """Real HTTP against a local server; the resolver stands in for DNS."""

    @classmethod
    def setUpClass(cls):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.server.seen.append((self.path, self.rfile.read(length), dict(self.headers)))
                if self.path == "/moved":
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                    return
                status = 500 if self.path == "/broken" else 204
                self.send_response(status)
                self.end_headers()
                if status == 500:
                    self.wfile.write(b"x" * 1000)

            def log_message(self, *args):
                pass

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.seen = []
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.stack = env.Stack()
        import transport
        self.transport = transport
        self.private = lambda host, port: ["10.1.2.3"]

    def tearDown(self):
        self.stack.close()

    def test_a_post_and_its_outcome(self):
        outcome = self.transport.post(self.base + "/in", b'{"a":1}', {"MV-Webhook-Id": "evt_1"}, resolver=self.private)
        self.assertTrue(outcome.delivered)
        self.assertEqual(outcome.status, 204)
        path, body, headers = self.server.seen[-1]
        self.assertEqual((path, body, headers["Content-Type"]), ("/in", b'{"a":1}', "application/json"))

    def test_a_redirect_is_a_failed_answer_and_is_not_followed(self):
        before = len(self.server.seen)
        outcome = self.transport.post(self.base + "/moved", b"{}", {}, resolver=self.private)
        self.assertEqual((outcome.status, outcome.delivered), (302, False))
        self.assertEqual(len(self.server.seen), before + 1)

    def test_an_error_answer_keeps_the_start_of_its_body(self):
        outcome = self.transport.post(self.base + "/broken", b"{}", {}, resolver=self.private)
        self.assertEqual(outcome.status, 500)
        self.assertEqual(len(outcome.response), self.transport.KEEP_CHARS)

    def test_refused_addresses(self):
        for address in ("127.0.0.1", "169.254.169.254", "0.0.0.0", "224.0.0.1", "::1", "fe80::1"):
            outcome = self.transport.post("https://receiver.example.test/x", b"{}", {},
                                          resolver=lambda h, p, a=address: [a])
            self.assertEqual(outcome.error, "address_not_allowed", address)
        for address in ("10.0.0.1", "192.168.1.5", "172.20.0.9", "203.0.113.7"):
            self.assertFalse(self.transport.refused_address(address), address)


if __name__ == "__main__":
    unittest.main()
