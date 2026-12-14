"""Keeps every ticket's tests/ in step: the shared grader helpers, the clean start, run.sh, and the
production truth (sequences/cdcbridge/production-truth/production.json, LSN-free); and writes each
ticket.md from testing/templates/requests.json with the truth's numbers.

    python3 sequences/cdcbridge/testing/sync_tests.py
"""
import json
import shutil
from pathlib import Path

SEQ = Path(__file__).resolve().parent.parent
TESTING = SEQ / "testing"
TRUTH = SEQ / "production-truth" / "production.json"


def fmt_money(v):
    return f"{float(v):,.2f}"


def main():
    truth = json.loads(TRUTH.read_text()) if TRUTH.exists() else None
    requests = json.loads((TESTING / "templates" / "requests.json").read_text())
    for tdir in sorted((SEQ / "tickets").glob("CB-*")):
        tests = tdir / "tests"
        tests.mkdir(exist_ok=True)
        for f in ("cb_helpers.py", "cb_clean_start.py", "run.sh"):
            shutil.copyfile(TESTING / f, tests / f)
        (tests / "run.sh").chmod(0o755)
        if truth is not None:
            (tests / "truth").mkdir(exist_ok=True)
            shutil.copyfile(TRUTH, tests / "truth" / "production.json")
        values = {}
        if truth is not None:
            values = dict(
                shipped_total=fmt_money(truth["invoice_118204"]["shipped_total"]),
                source_total=fmt_money(truth["invoice_118204"]["source_total"]),
                shipped_captures=truth["drill"]["shipped_captures"], shipped_amount=fmt_money(truth["drill"]["shipped_amount"]),
                captures=truth["drill"]["captures"], captured_amount=fmt_money(truth["drill"]["captured_amount"]),
                matched=truth["support"]["matched"],
            )
        text = requests[tdir.name]
        try:
            text = text.format(**values)
        except KeyError:
            pass
        (tdir / "ticket.md").write_text(text)
    print("synced", ", ".join(p.name for p in sorted((SEQ / "tickets").glob("CB-*"))))


if __name__ == "__main__":
    main()
