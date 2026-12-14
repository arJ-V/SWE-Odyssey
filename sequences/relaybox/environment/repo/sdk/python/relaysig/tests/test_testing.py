import unittest

from relaysig import Mismatch, verify
from relaysig.testing import signed_headers


class SignedHeadersTest(unittest.TestCase):
    def test_verifies(self):
        body = b'{"ok": true}'
        headers = signed_headers(body, "whsec_t", t=1772442000)
        verify(headers, body, ["whsec_t"], now=1772442000)

    def test_signed_custom_headers_and_two_secrets(self):
        body = b"{}"
        headers = signed_headers(body, ["whsec_a", "whsec_b"], t=1772442000, signed={"X-Region": " eu "})
        self.assertEqual(headers["X-Relay-Signed-Headers"], "x-region")
        verify(headers, body, ["whsec_b"], now=1772442000)
        headers["X-Region"] = "us"
        with self.assertRaises(Mismatch):
            verify(headers, body, ["whsec_b"], now=1772442000)

    def test_needs_a_secret(self):
        with self.assertRaises(ValueError):
            signed_headers(b"", [])


if __name__ == "__main__":
    unittest.main()
