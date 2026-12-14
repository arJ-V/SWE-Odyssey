import unittest

from relaysig import (Expired, Malformed, Mismatch, NoSignature, Verifier, canonical, parse_signature, reserved,
                      sign, signed_header_lines, verify)

SECRET = "whsec_dGVzdA"
OLD = "whsec_b2xk"


def signed(body=b'{"n":1}', t=1772442000, secrets=(SECRET,), headers=()):
    lines = sorted("%s:%s" % (n.lower(), v.strip()) for n, v in headers)
    string = canonical("dlv_1", t, lines, body)
    out = list(headers)
    if headers:
        out.append(("X-Relay-Signed-Headers", ",".join(n.lower() for n, _ in headers)))
    out.append(("X-Relay-Delivery", "dlv_1"))
    out.append(("X-Relay-Signature", "t=%d,%s" % (t, ",".join("v1=" + sign(s, string) for s in secrets))))
    return out, body


class VerifyTest(unittest.TestCase):
    def test_passes(self):
        headers, body = signed()
        verify(headers, body, [SECRET], now=1772442000)

    def test_header_names_any_case(self):
        headers, body = signed()
        verify({n.upper(): v for n, v in headers}, body, [SECRET], now=1772442000)

    def test_changed_body_fails(self):
        headers, _ = signed()
        with self.assertRaises(Mismatch):
            verify(headers, b'{"n":2}', [SECRET], now=1772442000)

    def test_tolerance(self):
        headers, body = signed()
        verify(headers, body, [SECRET], now=1772442000 + 300)
        with self.assertRaises(Expired):
            verify(headers, body, [SECRET], now=1772442000 + 301)
        with self.assertRaises(Expired):
            verify(headers, body, [SECRET], now=1772442000 - 301)

    def test_rotation_either_secret(self):
        headers, body = signed(secrets=(OLD, SECRET))
        verify(headers, body, [SECRET], now=1772442000)
        verify(headers, body, [OLD], now=1772442000)
        verify(headers, body, ["whsec_other", OLD], now=1772442000)
        with self.assertRaises(Mismatch):
            verify(headers, body, ["whsec_other"], now=1772442000)

    def test_signed_headers(self):
        headers, body = signed(headers=[("X-Tenant-Region", " eu-west "), ("X-Partner", "acme")])
        verify(headers, body, [SECRET], now=1772442000)
        tampered = [(n, "us-east" if n == "X-Tenant-Region" else v) for n, v in headers]
        with self.assertRaises(Mismatch):
            verify(tampered, body, [SECRET], now=1772442000)
        missing = [(n, v) for n, v in headers if n != "X-Partner"]
        with self.assertRaises(Malformed):
            verify(missing, body, [SECRET], now=1772442000)

    def test_signed_header_lines_sorted_and_trimmed(self):
        lines = signed_header_lines([("X-B", " 2 "), ("x-a", "1"), ("X-Relay-Signed-Headers", "x-b, X-A")])
        self.assertEqual(lines, ["x-a:1", "x-b:2"])
        self.assertEqual(signed_header_lines([("X-A", "1")]), [])

    def test_no_signature(self):
        with self.assertRaises(NoSignature):
            verify([("X-Relay-Delivery", "dlv_1")], b"", [SECRET], now=0)

    def test_parse(self):
        self.assertEqual(parse_signature("t=5,v1=aa,v2=zz,v1=bb"), (5, ["aa", "bb"]))
        for bad in ["v1=aa", "t=5", "t=x,v1=aa", "t=1,t=2,v1=aa", "garbage"]:
            with self.subTest(header=bad), self.assertRaises(Malformed):
                parse_signature(bad)

    def test_needs_a_delivery_id(self):
        headers, body = signed()
        headers = [(n, v) for n, v in headers if n != "X-Relay-Delivery"]
        with self.assertRaises(Malformed):
            verify(headers, body, [SECRET], now=1772442000)

    def test_reserved(self):
        for name in ["Host", "content-type", "X-Relay-Anything", " user-agent "]:
            self.assertTrue(reserved(name), name)
        self.assertFalse(reserved("X-Partner"))

    def test_verifier(self):
        headers, body = signed()
        v = Verifier([SECRET], clock=lambda: 1772442000)
        self.assertTrue(v.is_valid(headers, body))
        self.assertFalse(v.is_valid(headers, body + b" "))
        with self.assertRaises(ValueError):
            Verifier([])


if __name__ == "__main__":
    unittest.main()
