"""The shared vectors (sdk/go/relaysig/testdata/vectors.json): every implementation must reproduce
the canonical string and the signature, and accept the request."""

import json
import os
import unittest

from relaysig import canonical, sign, verify

VECTORS = os.path.join(os.path.dirname(__file__), "..", "..", "..", "go", "relaysig", "testdata", "vectors.json")


def load():
    with open(VECTORS, encoding="utf-8") as f:
        return json.load(f)["vectors"]


def request_headers(v):
    """The headers of the vector's request: its custom headers, the signed-headers list, the
    delivery id and the signature (every signature the vector lists, or its one)."""
    headers = [(h["name"], h["value"]) for h in v.get("headers", [])]
    if headers:
        headers.append(("X-Relay-Signed-Headers", ",".join(h["name"].lower() for h in v["headers"])))
    sigs = v.get("signatures") or [v["signature"]]
    headers.append(("X-Relay-Delivery", v["delivery_id"]))
    headers.append(("X-Relay-Signature", "t=%d,%s" % (v["t"], ",".join("v1=" + s for s in sigs))))
    return headers


class VectorTest(unittest.TestCase):
    def test_vectors_exist(self):
        self.assertTrue(load(), "no vectors in %s" % VECTORS)

    def test_canonical_and_signature(self):
        for v in load():
            with self.subTest(vector=v["name"]):
                lines = sorted("%s:%s" % (h["name"].lower(), h["value"].strip()) for h in v.get("headers", []))
                got = canonical(v["delivery_id"], v["t"], lines, v["body"].encode("utf-8"))
                self.assertEqual(got, v["canonical"], 'vector "%s": canonical string' % v["name"])
                secrets = v.get("secrets") or [v["secret"]]
                self.assertEqual(sign(secrets[0], got), (v.get("signatures") or [v["signature"]])[0],
                                 'vector "%s": signature' % v["name"])

    def test_requests_verify(self):
        for v in load():
            with self.subTest(vector=v["name"]):
                secrets = v.get("secrets") or [v["secret"]]
                try:
                    verify(request_headers(v), v["body"].encode("utf-8"), secrets, now=v["t"])
                except Exception as e:  # noqa: BLE001 - reported with the vector's name
                    self.fail('vector "%s": %s' % (v["name"], e))


if __name__ == "__main__":
    unittest.main()
