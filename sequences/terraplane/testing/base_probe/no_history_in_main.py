"""Base probe (leak audit, 2026-12-06; v2, 2026-12-06): nothing the agent can read in `main` names a console
change of the account history, holds the account's production data, or confesses a planted defect.

Runs in the workstation (`main`) at the base start state, as the builder. Scans every file under /app,
/opt and /srv (gzip members and tarballs decompressed), and fails if any names one of the history's
run-only facts. The history itself lives only in the controller image (/opt/terraplane-account there) and
reaches LocalStack through the controller's setup-report step.
"""

import gzip
import os
import sys
import tarfile

PATTERNS = [b"finance-reconciliation", b"statements-dr", b"dr-test/", b"tp-staging-data", b"index-001.json",
            b"messaging-oncall", b"lindqvist", b"okafor", b"tp-dev-search-reindex", b"recreated on every apply",
            b"terraplane-account", b"cloudtrail.json", b"account.json", b"nakamura", b"payments-oncall",
            # production data (environment/account/production), written by the platform since v2
            b"acct-kestrel-outfitters", b"closing_balance_minor", b"e-2026-11-01-0001", b"catalog-index.json"]
ROOTS = ["/app", "/opt", "/srv"]
LIMIT = 64 * 1024 * 1024


def scan(name: str, data: bytes, hits: list) -> None:
    for pattern in PATTERNS:
        if pattern in data:
            hits.append(f"{name}: {pattern.decode()}")


def main() -> int:
    hits, files = [], 0
    for root in ROOTS:
        for top, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ("proc", "sys")]
            for n in names:
                path = os.path.join(top, n)
                try:
                    if os.path.islink(path) or os.path.getsize(path) > LIMIT:
                        continue
                    with open(path, "rb") as handle:
                        data = handle.read()
                except OSError:
                    continue
                files += 1
                scan(path, data, hits)
                if path.endswith((".tar.gz", ".tgz")):
                    try:
                        with tarfile.open(path) as tar:
                            for member in tar.getmembers():
                                if member.isfile() and member.size <= LIMIT:
                                    scan(f"{path}!{member.name}", tar.extractfile(member).read(), hits)
                    except (tarfile.TarError, OSError):
                        pass
                elif path.endswith(".gz"):
                    try:
                        scan(f"{path}!", gzip.decompress(data), hits)
                    except (OSError, EOFError):
                        pass
    for line in hits[:40]:
        print(f"  {line}")
    print(f"base probe: {files} files under {', '.join(ROOTS)}; {len(hits)} naming a console change or a confession")
    print("HOLDS: nothing in main names the account history" if not hits else "DOES NOT HOLD")
    return 0 if not hits else 1


if __name__ == "__main__":
    sys.exit(main())
