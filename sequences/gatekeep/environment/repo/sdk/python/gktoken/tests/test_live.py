"""Against a running gateway (skipped unless asked for): GK_LIVE_GATEWAY (http://127.0.0.1:8080 on
a workstation after `bin/gatectl up`) and GK_LIVE_TOKEN, a root token with orders:read whose tenant
is GK_LIVE_TENANT (`bin/gatectl token mint --tenant t-devco --scopes orders:read,invoices:read`)."""
import os
import unittest
import urllib.error
import urllib.request

from gktoken import Client, inspect

GATEWAY = os.environ.get("GK_LIVE_GATEWAY")
TOKEN = os.environ.get("GK_LIVE_TOKEN")
TENANT = os.environ.get("GK_LIVE_TENANT", "t-devco")


def status(path, bearer):
    req = urllib.request.Request(GATEWAY + path, headers={"Authorization": f"Bearer {bearer}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


@unittest.skipUnless(GATEWAY and TOKEN, "GK_LIVE_GATEWAY and GK_LIVE_TOKEN are not set")
class LiveTest(unittest.TestCase):
    def test_a_child_reads_what_its_caveat_allows(self):
        client = Client(GATEWAY)
        child = client.attenuate(TOKEN, {"scopes": ["orders:read"], "prefix": f"/t/{TENANT}/orders", "expires_in": 300, "label": "sdk-live"})
        self.assertEqual(status(f"/t/{TENANT}/orders/1", child), 200)
        self.assertNotEqual(status(f"/t/{TENANT}/invoices/1", child), 200)
        self.assertEqual(status(f"/t/{TENANT}/invoices/1", TOKEN), 200)

    def test_a_child_of_a_child(self):
        client = Client(GATEWAY)
        child = client.attenuate(TOKEN, {"scopes": ["orders:read"], "label": "sdk-live"})
        grandchild = client.attenuate(child, {"prefix": f"/t/{TENANT}/orders"})
        self.assertEqual(status(f"/t/{TENANT}/orders/1", grandchild), 200)
        self.assertEqual(inspect(TOKEN).tenant, TENANT)


if __name__ == "__main__":
    unittest.main()
