"""The tenant's routes: endpoints, secrets shown once, validation, tests, events and attempts, and the
operator actions."""

from __future__ import annotations

import json
import unittest

from tests.webhooks import webhooks_env as env

T0 = env.EPOCH
URL = "https://hooks.example.test/mediavault"


class Routes(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        self.stack.tenant()
        self.stack.tenant(env.OTHER)

    def tearDown(self):
        self.stack.close()

    def call(self, method, resource, **kwargs):
        return env.answer(self.stack.handler.handler(env.request(method, resource, **kwargs), None))

    def create(self, **body):
        return self.call("POST", "/webhooks", body=dict({"url": URL}, **body))

    def test_an_endpoint_and_its_secret_shown_once(self):
        status, made = self.create(description="CMS")
        self.assertEqual(status, 201)
        self.assertTrue(made["secret"].startswith("whsec_"))
        self.assertEqual(made["events"], ["asset.ready", "asset.failed", "asset.deleted", "asset.restored"])
        self.assertEqual((made["status"], made["description"]), ("enabled", "CMS"))
        status, listed = self.call("GET", "/webhooks")
        self.assertEqual([e["endpoint_id"] for e in listed["endpoints"]], [made["endpoint_id"]])
        status, one = self.call("GET", "/webhooks/{id}", params={"id": made["endpoint_id"]})
        for shown in (listed["endpoints"][0], one):
            self.assertNotIn("secret", shown)
            self.assertNotIn(made["secret"], json.dumps(shown))

    def test_what_is_refused(self):
        refused = {
            "bad_url": [{"url": "ftp://hooks.example.test/"}, {"url": "https://user:pw@hooks.example.test/"},
                        {"url": "https://hooks.example.test/#x"}, {"url": "http://127.0.0.1/"},
                        {"url": "http://169.254.169.254/latest"}, {"url": "https://hooks.example.test:99999/"},
                        {"url": "https://" + "a" * 2050}, {"url": 7}],
            "bad_events": [{"url": URL, "events": []}, {"url": URL, "events": ["webhook.test"]},
                           {"url": URL, "events": "asset.ready"}],
            "bad_request": [{"url": URL, "secret": "mine"}, {"url": URL, "description": "x" * 201}],
        }
        for code, bodies in refused.items():
            for body in bodies:
                status, answer = self.call("POST", "/webhooks", body=body)
                self.assertEqual((status, answer["error"]), (400, code), body)
        self.assertEqual(self.call("POST", "/webhooks", body={"url": URL}, tenant=None)[0], 401)
        self.assertEqual(self.call("POST", "/webhooks", body={"url": URL}, tenant="t-devnobody")[1]["error"], "unknown_tenant")

    def test_at_most_ten_endpoints(self):
        for _ in range(10):
            self.assertEqual(self.create()[0], 201)
        self.assertEqual(self.create(), (409, {"error": "too_many_endpoints",
                                               "message": "a tenant has at most 10 endpoints; delete one first"}))

    def test_another_tenants_endpoint_is_not_found(self):
        _, made = self.create()
        for method, resource in (("GET", "/webhooks/{id}"), ("PATCH", "/webhooks/{id}"), ("DELETE", "/webhooks/{id}"),
                                 ("POST", "/webhooks/{id}/secret"), ("POST", "/webhooks/{id}/test"),
                                 ("GET", "/webhooks/{id}/deliveries")):
            status, answer = self.call(method, resource, params={"id": made["endpoint_id"]}, tenant=env.OTHER,
                                       body={"enabled": False})
            self.assertEqual((status, answer["error"]), (404, "endpoint_not_found"), resource)

    def test_change_disable_enable_and_delete(self):
        _, made = self.create()
        params = {"id": made["endpoint_id"]}
        status, changed = self.call("PATCH", "/webhooks/{id}", params=params,
                                    body={"events": ["asset.deleted", "asset.ready"], "enabled": False})
        self.assertEqual(changed["events"], ["asset.ready", "asset.deleted"])
        self.assertEqual((changed["status"], changed["disabled_reason"]), ("disabled", "disabled by the tenant"))
        status, changed = self.call("PATCH", "/webhooks/{id}", params=params, body={"enabled": True})
        self.assertEqual(changed["status"], "enabled")
        self.assertNotIn("disabled_reason", changed)
        self.assertEqual(self.call("PATCH", "/webhooks/{id}", params=params, body={})[1]["error"], "bad_request")
        self.assertEqual(self.call("PATCH", "/webhooks/{id}", params=params, body={"enabled": "yes"})[0], 400)
        self.assertEqual(self.call("DELETE", "/webhooks/{id}", params=params), (200, {"endpoint_id": made["endpoint_id"],
                                                                                       "deleted": True}))
        self.assertEqual(self.call("GET", "/webhooks/{id}", params=params)[0], 404)

    def test_rotation_answers_the_new_secret_once(self):
        _, made = self.create()
        status, rotated = self.call("POST", "/webhooks/{id}/secret", params={"id": made["endpoint_id"]})
        self.assertEqual(status, 200)
        self.assertNotEqual(rotated["secret"], made["secret"])
        self.assertIn("previous_secret_valid_until", rotated)
        from common import webhook_store
        stored = webhook_store.endpoint(env.TENANT, made["endpoint_id"])
        self.assertEqual(webhook_store.unseal(stored), rotated["secret"])
        self.assertEqual(webhook_store.unseal(stored, "previous_secret"), made["secret"])

    def test_a_test_delivery(self):
        _, made = self.create()
        import deliver
        receiver = env.Receiver(200)
        keep = deliver.attempt_once.__kwdefaults__
        deliver.attempt_once.__kwdefaults__ = {"post": receiver}
        try:
            status, outcome = self.call("POST", "/webhooks/{id}/test", params={"id": made["endpoint_id"]})
        finally:
            deliver.attempt_once.__kwdefaults__ = keep
        self.assertEqual((status, outcome["delivered"], outcome["http_status"]), (200, True, 200))
        body = json.loads(receiver.posts[0]["body"])
        self.assertEqual((body["type"], body["data"]), ("webhook.test", {"endpoint_id": made["endpoint_id"]}))
        self.assertEqual(self.stack.events(), [])                    # a test is not an event
        status, listed = self.call("GET", "/webhooks/{id}/deliveries", params={"id": made["endpoint_id"]})
        self.assertEqual([(d["type"], d["test"]) for d in listed["deliveries"]], [("webhook.test", True)])

    def test_deliveries_newest_first_in_pages(self):
        _, made = self.create()
        from common import webhook_store
        for n in range(5):
            webhook_store.record_attempt(env.TENANT, {"endpoint_id": made["endpoint_id"], "event_id": f"evt_{n}",
                                                      "attempt": 1, "outcome": "delivered", "at_ms": (T0 + n) * 1000})
        seen, cursor = [], None
        while True:
            query = {"limit": "2", **({"cursor": cursor} if cursor else {})}
            status, page = self.call("GET", "/webhooks/{id}/deliveries", params={"id": made["endpoint_id"]}, query=query)
            seen += [d["event_id"] for d in page["deliveries"]]
            cursor = page["next"]
            if not cursor:
                break
        self.assertEqual(seen, [f"evt_{n}" for n in reversed(range(5))])
        bad = self.call("GET", "/webhooks/{id}/deliveries", params={"id": made["endpoint_id"]}, query={"cursor": "!!"})
        self.assertEqual(bad[1]["error"], "bad_cursor")
        self.assertEqual(self.call("GET", "/webhooks/{id}/deliveries", params={"id": made["endpoint_id"]},
                                   query={"limit": "0"})[0], 400)

    def test_events_of_the_tenant_and_of_one_asset(self):
        self.create()
        record = env.asset(at=T0)
        self.stack.store(record)
        self.stack.batch(("MODIFY", record, T0))
        deleted = self.stack.changed(record, T0 + 10, state="deleted")
        self.stack.batch(("MODIFY", deleted, T0 + 10))
        status, listed = self.call("GET", "/webhooks/events")
        ids = [e["event_id"] for e in listed["events"]]
        self.assertEqual(ids, sorted(ids, reverse=True))                 # newest first (ids start with the time)
        self.assertEqual(sorted(e["type"] for e in listed["events"]), ["asset.deleted", "asset.ready"])
        status, one = self.call("GET", "/webhooks/events", query={"asset_id": record["asset_id"]})
        self.assertEqual([e["type"] for e in one["events"]], ["asset.ready", "asset.deleted"])
        self.assertEqual(self.call("GET", "/webhooks/events", tenant=env.OTHER)[1]["events"], [])


class Actions(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        self.stack.tenant()
        self.endpoint, _ = self.stack.endpoint()
        record = env.asset(at=T0)
        self.stack.store(record)
        self.stack.batch(("MODIFY", record, T0))
        self.event = self.stack.events()[0]

    def tearDown(self):
        self.stack.close()

    def run_action(self, **payload):
        return self.stack.handler.handler(payload, None)

    def test_replay_sends_the_same_event_again(self):
        answer = self.run_action(action="replay", tenant_id=env.TENANT, event_id=self.event["event_id"])
        self.assertEqual((answer["ok"], answer["queued"]), (True, 1))
        bodies = self.stack.sqs.bodies()
        self.assertEqual(len(bodies), 2)
        self.assertEqual(bodies[0], bodies[1])
        self.assertFalse(self.run_action(action="replay", tenant_id=env.TENANT, event_id="evt_x")["ok"])
        self.assertFalse(self.run_action(action="replay", event_id=self.event["event_id"])["ok"])

    def test_redrive_moves_dead_letters_back(self):
        queue = self.stack.sqs.queues
        queue["webhook-dlq"] = list(queue["webhook-deliveries"])
        queue["webhook-deliveries"] = []
        other = self.stack.queueing.message(env.OTHER, "evt_y", "whk_y")
        queue["webhook-dlq"].append({"MessageId": "m-x", "ReceiptHandle": "r-x", "Body": other})
        answer = self.run_action(action="redrive", tenant_id=env.TENANT)
        self.assertEqual((answer["moved"], answer["left"]), (1, 1))
        self.assertEqual([b["tenant_id"] for b in self.stack.sqs.bodies()], [env.TENANT])
        self.assertEqual(len(queue["webhook-dlq"]), 1)
        self.assertFalse(self.run_action(action="redrive", limit=0)["ok"])

    def test_stats_endpoints_and_unknown(self):
        self.assertEqual(self.run_action(action="stats")["deliveries"]["waiting"], 1)
        listed = self.run_action(action="endpoints", tenant_id=env.TENANT)["endpoints"]
        self.assertEqual([e["endpoint_id"] for e in listed], [self.endpoint["endpoint_id"]])
        self.assertNotIn("secret", listed[0])
        self.assertFalse(self.run_action(action="everything")["ok"])
        self.assertFalse(self.stack.handler.handler({}, None)["ok"])


if __name__ == "__main__":
    unittest.main()
