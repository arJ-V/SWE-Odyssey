#!/usr/bin/env python3
"""Run a ticket's checks and record each as a JUnit report in $ATLAS_OUT (used by tickets' run.sh).

    atlas_run.py pytest --name NAME FILE...        pytest on the files -> $ATLAS_OUT/junit-NAME.xml
    atlas_run.py check  --name NAME -- CMD ARG...  any command; exit 0 = pass -> junit-NAME.xml (one test)
    atlas_run.py details                           $ATLAS_OUT/details.json from every junit-*.xml and
                                                   the ticket's grading lists ($ATLAS_GRADING)
    atlas_run.py regression --plan FILE --root DIR chain sequences, called by test.sh after run.sh: the
                                                   named tests of earlier tickets (FILE: {ticket id:
                                                   [test names]}; DIR/<ticket id>/ = that ticket's tests/)
                                                   -> junit-regression-<ticket id>.xml with every test
                                                   reported as "<ticket id>:<test name>", then details

Each subcommand exits with the check's own status, so run.sh can chain them. test.sh decides the
verdict from run.sh's exit code AND these reports (verdict.py); neither alone is trusted.
pytest runs with -I -B, no cache provider, no config file (-c /dev/null) and its rootdir in a
scratch directory, so nothing in the agent's tree or in /memory can configure it. It runs through
atlas_pytest.py, which reports a pytest.fail() raised by a fixture as the test's failure rather
than an error (graders fail that way when a pipeline never converges).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape


def out_dir() -> Path:
    path = Path(os.environ["ATLAS_OUT"])
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_pytest(name: str, files: list[str], env: dict | None = None) -> int:
    out = out_dir()
    junit = out / f"junit-{name}.xml"
    junit.unlink(missing_ok=True)
    # Under the prefix setup.sh and test.sh scrub (templates/lib_scrub.sh), with pytest's tmp_path
    # inside it (--basetemp), not in /tmp/pytest-of-root/, which pytest keeps between runs.
    with tempfile.TemporaryDirectory(prefix="odyssey-grade-pytest-") as rootdir:
        # atlas_pytest.py = pytest plus one plugin: pytest.fail() from a fixture is the test's
        # failure, not an error (see its docstring).
        cmd = [sys.executable, "-I", "-B", str(Path(__file__).resolve().with_name("atlas_pytest.py")),
               "-p", "no:cacheprovider", "-c", os.devnull,
               "--rootdir", rootdir, f"--basetemp={os.path.join(rootdir, 'basetemp')}",
               f"--junitxml={junit}", "-o", "junit_family=xunit2",
               "-rA", "-v", *files]
        print(f"[atlas_run] {' '.join(cmd)}", flush=True)
        return subprocess.call(cmd, cwd=rootdir, env=env)


def run_regression(plan_file: str, root: str) -> int:
    """Run the named tests of earlier tickets from their own tests/ directories.

    Each ticket's tests run with ATLAS_TICKET_DIR pointing at that ticket's directory, and only
    the named tests are selected (atlas_pytest.py, ATLAS_ONLY_TESTS). The report is rewritten so
    that every test is called "<ticket id>:<test name>": a regression check can then never be
    confused with a test of the same name in the current ticket. A named test that was not
    collected is reported as an error.
    """
    plan = json.loads(Path(plan_file).read_text())
    out = out_dir()
    status = 0
    for ticket, tests in plan.items():
        directory = Path(root) / ticket
        files = sorted(str(p) for p in directory.glob("test_*.py"))
        name = f"regression-{ticket}"
        junit = out / f"junit-{name}.xml"
        outcomes: dict[str, str] = {}
        if files:
            env = dict(os.environ, ATLAS_TICKET_DIR=str(directory), ATLAS_ONLY_TESTS=json.dumps(tests))
            run_pytest(name, files, env=env)
            try:
                outcomes = parse_junit(junit)
            except (OSError, ET.ParseError) as exc:
                print(f"[atlas_run] regression {ticket}: no readable report: {exc}", file=sys.stderr)
        cases = []
        for test in tests:
            outcome = outcomes.get(test, "missing")
            body = ""
            if outcome == "failed":
                body = '<failure message="regression check failed"/>'
            elif outcome != "passed":
                body = f'<error message="regression check {escape(outcome)}"/>'
            if outcome != "passed":
                status = 1
            print(f"[atlas_run] regression {ticket}:{test}: {outcome}", flush=True)
            cases.append(f'<testcase classname="atlas.regression" name="{escape(ticket)}:{escape(test)}">{body}'
                         f'</testcase>')
        junit.write_text(
            f'<?xml version="1.0" encoding="utf-8"?>\n<testsuites><testsuite name="{escape(name)}" '
            f'tests="{len(cases)}">{"".join(cases)}</testsuite></testsuites>\n')
    details()
    return status


def run_check(name: str, command: list[str]) -> int:
    out = out_dir()
    start = time.monotonic()
    result = subprocess.run(command, capture_output=True, text=True)
    seconds = time.monotonic() - start
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    failure = ""
    if result.returncode != 0:
        tail = (result.stdout + result.stderr)[-4000:]
        failure = f'<failure message="exit {result.returncode}">{escape(tail)}</failure>'
    (out / f"junit-{name}.xml").write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<testsuites><testsuite name="{escape(name)}" tests="1" '
        f'failures="{1 if failure else 0}" errors="0" skipped="0" time="{seconds:.3f}">'
        f'<testcase classname="atlas.check" name="{escape(name)}" time="{seconds:.3f}">{failure}</testcase>'
        f'</testsuite></testsuites>\n')
    return result.returncode


def parse_junit(path: Path) -> dict[str, str]:
    """test name -> passed | failed | error | skipped."""
    outcomes = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        name = case.get("name", "")
        if case.find("error") is not None:
            outcomes[name] = "error"
        elif case.find("failure") is not None:
            outcomes[name] = "failed"
        elif case.find("skipped") is not None:
            outcomes[name] = "skipped"
        else:
            outcomes[name] = "passed"
    return outcomes


def details() -> int:
    out = out_dir()
    outcomes: dict[str, str] = {}
    for junit in sorted(out.glob("junit-*.xml")):
        try:
            outcomes.update(parse_junit(junit))
        except ET.ParseError as exc:
            outcomes[f"<unreadable {junit.name}>"] = "error"
            print(f"[atlas_run] {junit}: {exc}", file=sys.stderr)
    grading = {}
    if os.environ.get("ATLAS_GRADING") and Path(os.environ["ATLAS_GRADING"]).is_file():
        grading = json.loads(Path(os.environ["ATLAS_GRADING"]).read_text())
    groups = {"fail_to_pass": grading.get("fail_to_pass", []), "pass_to_pass": grading.get("pass_to_pass", [])}
    listed = {t for names in groups.values() for t in names}
    groups["other"] = sorted(t for t in outcomes if t not in listed)
    result = {}
    for group, names in groups.items():
        counts = {"tests": len(names), "passed": 0, "failed": 0, "errors": 0, "skipped": 0}
        for test in names:
            status = outcomes.get(test, "missing")
            key = {"passed": "passed", "failed": "failed", "skipped": "skipped"}.get(status, "errors")
            counts[key] += 1
        counts["outcomes"] = {t: outcomes.get(t, "missing") for t in names}
        result[group] = counts
    (out / "details.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pytest")
    p.add_argument("--name", required=True)
    p.add_argument("files", nargs="+")
    c = sub.add_parser("check")
    c.add_argument("--name", required=True)
    c.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("details")
    r = sub.add_parser("regression")
    r.add_argument("--plan", required=True)
    r.add_argument("--root", required=True)
    args = parser.parse_args()
    if args.cmd == "pytest":
        return run_pytest(args.name, args.files)
    if args.cmd == "check":
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not command:
            parser.error("check needs a command after --")
        return run_check(args.name, command)
    if args.cmd == "regression":
        return run_regression(args.plan, args.root)
    return details()


if __name__ == "__main__":
    sys.exit(main())
