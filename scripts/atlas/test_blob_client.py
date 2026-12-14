"""Offline tests of the compose graders' stdlib blob store client (templates/compose/blob_client.py):
its SigV4 signer against AWS's published S3 examples and the SigV4 suite's get-vanilla.

    uv run --python 3.12 python -m pytest -q scripts/atlas/test_blob_client.py   (or python3 -m unittest)
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "templates" / "compose"))

import blob_client as bc  # noqa: E402

SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
DATE = "20130524T000000Z"
HOST = "examplebucket.s3.amazonaws.com"


class S3DocumentationVectors(unittest.TestCase):
    """Amazon S3 API reference, "Signature Calculations for the Authorization Header: Transferring
    Payload in a Single Chunk"."""

    def sig(self, method, path, params, headers, payload):
        return bc.signature(SECRET, DATE, method, bc.uri_encode(path, keep_slash=True), bc.canonical_query(params),
                            headers, payload)[1]

    def test_get_object(self):
        headers = {"host": HOST, "range": "bytes=0-9", "x-amz-content-sha256": bc.EMPTY_SHA256, "x-amz-date": DATE}
        self.assertEqual(self.sig("GET", "/test.txt", [], headers, bc.EMPTY_SHA256),
                         "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")

    def test_put_object(self):
        payload = "44ce7dd67c959e0d3524ffac1771dfbba87d2b6b4b4e99e42034a8b803f8b072"
        headers = {"date": "Fri, 24 May 2013 00:00:00 GMT", "host": HOST, "x-amz-content-sha256": payload,
                   "x-amz-date": DATE, "x-amz-storage-class": "REDUCED_REDUNDANCY"}
        self.assertEqual(self.sig("PUT", "/test$file.text", [], headers, payload),
                         "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd")

    def test_get_bucket_lifecycle(self):
        headers = {"host": HOST, "x-amz-content-sha256": bc.EMPTY_SHA256, "x-amz-date": DATE}
        self.assertEqual(self.sig("GET", "/", [("lifecycle", "")], headers, bc.EMPTY_SHA256),
                         "fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543")

    def test_list_objects(self):
        headers = {"host": HOST, "x-amz-content-sha256": bc.EMPTY_SHA256, "x-amz-date": DATE}
        self.assertEqual(self.sig("GET", "/", [("max-keys", "2"), ("prefix", "J")], headers, bc.EMPTY_SHA256),
                         "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7")


class Encoding(unittest.TestCase):
    def test_suite_get_vanilla(self):
        signed, sig = bc.signature("wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY", "20150830T123600Z", "GET", "/", "",
                                   {"host": "example.amazonaws.com", "x-amz-date": "20150830T123600Z"},
                                   bc.EMPTY_SHA256, service="service")
        self.assertEqual((signed, sig), ("host;x-amz-date", "5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31"))

    def test_uri_and_query(self):
        self.assertEqual(bc.uri_encode("/a b/c+d~é", keep_slash=True), "/a%20b/c%2Bd~%C3%A9")
        self.assertEqual(bc.canonical_query([("prefix", "a/b"), ("list-type", "2"), ("delimiter", "/")]),
                         "delimiter=%2F&list-type=2&prefix=a%2Fb")

    def test_endpoint_and_identity(self):
        c = bc.BlobClient.from_env({"AWS_ENDPOINT_URL_S3": "http://blob:9000", "AWS_ACCESS_KEY_ID": "verifier",
                                    "AWS_SECRET_ACCESS_KEY": "s3cr3t-s3cr3t"})
        self.assertEqual((c.host, c.port, c.netloc), ("blob", 9000, "blob:9000"))
        with self.assertRaises(ValueError):
            bc.BlobClient("https://blob:9000", "a", "b")


if __name__ == "__main__":
    unittest.main()
