"""PB13, offline half: blob_client's signer against the AWS SigV4 test suite (botocore's copy,
tests/unit/auth/aws4_testsuite) and the S3 documentation examples.

    python3 aws4_suite.py <aws4_testsuite dir>

The S3 signer does not normalise paths (S3 keys are opaque), so the suite's normalize-path cases,
which expect a normalised canonical URI, do not apply and are reported as skipped."""

import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.environ.get("BLOB_LIB", "/blib"))
import blob_client  # noqa: E402

SECRET = "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
results = {"pass": [], "fail": [], "skip": []}


def run_case(name, req_text, authz, creq):
    head, _, body = req_text.replace("\r\n", "\n").partition("\n\n")
    lines = head.split("\n")
    method, rest = lines[0].split(" ", 1)
    target = rest.rsplit(" HTTP/", 1)[0]
    headers, last = {}, None
    for line in lines[1:]:
        if line[:1] in (" ", "\t") and last:  # a folded line continues the value
            headers[last] += " " + line.strip()
            continue
        k, _, v = line.partition(":")
        last = k.strip().lower()
        headers[last] = (headers[last] + "," + v.strip()) if last in headers else v.strip()
    path, _, query = target.partition("?")
    params = [(urllib.parse.unquote(k), urllib.parse.unquote(v)) for k, _, v in
              (p.partition("=") for p in query.split("&") if p)]
    want_signed = re.search(r"SignedHeaders=([^,]+)", authz).group(1)
    want_sig = re.search(r"Signature=([0-9a-f]+)", authz).group(1)
    # The session token is a signer input the suite gives out of band (botocore passes it with the
    # credentials); it appears only in the expected canonical request.
    token = re.search(r"^x-amz-security-token:(.*)$", creq, re.M)
    if token and "x-amz-security-token" not in headers:
        headers["x-amz-security-token"] = token.group(1)
    signed_headers = {h: headers.get(h, "") for h in want_signed.split(";")}
    uri = blob_client.uri_encode(urllib.parse.unquote(path), keep_slash=True)
    signed, sig = blob_client.signature(SECRET, headers["x-amz-date"], method, uri, blob_client.canonical_query(params),
                                        signed_headers, blob_client.hashlib.sha256(body.encode()).hexdigest(),
                                        service="service")
    return signed == want_signed and sig == want_sig


def main(suite):
    for dirpath, _, files in sorted(os.walk(suite)):
        for f in sorted(files):
            if not f.endswith(".req"):
                continue
            name = os.path.relpath(os.path.join(dirpath, f[:-4]), suite)
            authz_file = os.path.join(dirpath, f[:-4] + ".authz")
            if not os.path.exists(authz_file):
                continue
            req = open(os.path.join(dirpath, f), encoding="utf-8").read()
            if "normalize-path" in name:
                results["skip"].append(name)
                continue
            creq_file = os.path.join(dirpath, f[:-4] + ".creq")
            creq = open(creq_file, encoding="utf-8").read() if os.path.exists(creq_file) else ""
            ok = run_case(name, req, open(authz_file, encoding="utf-8").read(), creq)
            results["pass" if ok else "fail"].append(name)
    print(json.dumps({"passed": len(results["pass"]), "failed": results["fail"], "skipped": results["skip"]}))
    return 1 if results["fail"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
