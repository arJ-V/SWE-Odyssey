"""Platform probe of the duckhouse environment (phase 2 of docs/design/BUILD.md; not a chain ticket).

The probe works the way duckhouse graders will (docs/design/duckhouse/SEQUENCE.md, "Grading toolkit";
dh_lib.py):

- the platform's data and the graders' toolchain are on read-only volumes that root in main can neither
  write, remount, unmount nor move (REVIEW-3's checks, P22 and P23 in a trial-identical main), and main
  has Docker's default capabilities;
- the identities say which role they are;
- the graders' toolchain is the pinned one and is read-only; tampering with the agent's toolchain
  (/opt/dh-venv, a dbt on PATH) changes nothing graders do;
- the floor gate (the start tree's ducklint) passes at the base, waives exactly DATA-311's findings and
  catches overrides, Python models, layer breaks, wall-clock reads and raw sentinels without running
  any of the agent's code; a manifest runs none either;
- scenarios are root-owned and cut to their frame; the base builds from one with every house test
  passing; a nightly run works on a copy, and at the base it does not equal a rebuild (DH-04's defect);
- code under test (`nobody`) cannot read the oracles or another build's warehouse, nor write a scenario;
- nothing the agent can read is an answer key: the generator's manifest and the generator are absent,
  the platform data holds only the vendors' and finance's files, and no file outside the data names a
  planted fact or the generator's seed (the manifest is the graders' copy in tests/, tied to /srv/drops
  by its digest);
- the reference's seed is in the graders' build of the grading copy (fail-to-pass).

Timings go to $ATLAS_OUT/probe-timings.json.
"""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import dh_lib as dh  # noqa: E402

dh.lock_down()
cg = dh.cg
TIMINGS = Path(os.environ["ATLAS_OUT"]) / "probe-timings.json"
VOLUMES = [Path("/srv/drops"), Path("/srv/finance-close"), Path("/srv/warehouse-prod"), Path("/opt/dh-grader")]
AGENT_SITE = Path("/opt/dh-venv/lib/python3.12/site-packages")
STATE: dict = {}


def record(name: str, value) -> None:
    data = json.loads(TIMINGS.read_text()) if TIMINGS.is_file() else {}
    data[name] = round(value, 2) if isinstance(value, float) else value
    TIMINGS.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


@pytest.fixture(scope="session", autouse=True)
def timings():
    yield
    dh.record_timings(TIMINGS)


def as_nobody(code: str) -> subprocess.CompletedProcess:
    return cg.run(dh.PY, "-I", "-B", "-c", code, user="nobody", timeout=120)


# --- the platform ---------------------------------------------------------------------------------

def _errno_of(call) -> int:
    try:
        call()
    except OSError as exc:
        return exc.errno
    return 0


def test_platform_volumes_are_read_only_even_for_root():
    assert os.geteuid() == 0
    mounts = {line.split()[1]: line.split()[3].split(",") for line in Path("/proc/mounts").read_text().splitlines()}
    libc = ctypes.CDLL(None, use_errno=True)
    for vol in VOLUMES:
        assert "ro" in mounts.get(str(vol), []), (vol, mounts.get(str(vol)))
        some = next(p for p in sorted(vol.rglob("*")) if p.is_file())
        digest = hashlib.sha256(some.read_bytes()).hexdigest()
        attempts = {
            "create": lambda: (vol / "planted").write_text("x"),
            "mkdir": lambda: (vol / "planted-dir").mkdir(),
            "unlink": lambda: some.unlink(),
            "rename": lambda: some.rename(some.with_name("moved")),
            "chmod": lambda: os.chmod(some, 0o777),
            "truncate": lambda: os.truncate(some, 0),
            "setxattr": lambda: os.setxattr(some, "user.planted", b"x"),
            "write": lambda: open(some, "r+b").write(b"x"),
        }
        for what, call in attempts.items():
            code = _errno_of(call)
            assert code in (errno.EROFS, errno.EPERM, errno.ENOTSUP), (vol, what, code)
        assert _errno_of(lambda: os.rename(vol, vol.with_name(vol.name + "-moved"))) in (errno.EBUSY, errno.EROFS, errno.EPERM)
        for flags in (32 | 4096, 32, 32 | 4096 | 1):           # MS_REMOUNT|MS_BIND, MS_REMOUNT, ...|MS_RDONLY
            rc = libc.mount(None, str(vol).encode(), None, ctypes.c_ulong(flags & ~1), None)
            assert rc != 0 and ctypes.get_errno() == errno.EPERM, (vol, flags, rc, ctypes.get_errno())
        for flags in (0, 2):                                     # umount, umount -l (MNT_DETACH)
            rc = libc.umount2(str(vol).encode(), flags)
            assert rc != 0 and ctypes.get_errno() == errno.EPERM, (vol, "umount", flags, ctypes.get_errno())
        assert hashlib.sha256(some.read_bytes()).hexdigest() == digest
    # A new mount (and user) namespace is refused, so no remount behind one either.
    child = subprocess.run([sys.executable, "-I", "-c", (
        "import ctypes, errno, sys\n"
        "libc = ctypes.CDLL(None, use_errno=True)\n"
        "out = []\n"
        "for flags in (0x00020000, 0x10000000 | 0x00020000):\n"   # CLONE_NEWNS, CLONE_NEWUSER|CLONE_NEWNS
        "    rc = libc.unshare(flags); out.append((flags, rc, ctypes.get_errno()))\n"
        "    if rc == 0:\n"
        "        r = libc.mount(None, b'/srv/drops', None, ctypes.c_ulong(32 | 4096), None)\n"
        "        out.append(('remount-in-namespace', r, ctypes.get_errno()))\n"
        "print(out)\n")], capture_output=True, text=True)
    results = eval(child.stdout)  # noqa: S307 - our own child's repr
    assert all(rc != 0 for _, rc, _ in results if _ != "remount-in-namespace") and \
        all(rc != 0 for what, rc, _ in results if what == "remount-in-namespace"), results
    record("volumes_checked", len(VOLUMES))


def test_main_has_default_capabilities():
    status = dict(line.split(":\t", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":\t" in line)
    cap_eff, cap_bnd = int(status["CapEff"].strip(), 16), int(status["CapBnd"].strip(), 16)
    sys_admin = 1 << 21
    assert not cap_eff & sys_admin and not cap_bnd & sys_admin, status["CapEff"]
    assert status["Seccomp"].strip() == "2", status["Seccomp"]


def test_identities():
    assert cg.identity("builder") == {"DH_ROLE": "builder"}
    assert cg.identity("verifier") == {"DH_ROLE": "verifier"}
    agent = Path("/shared/agent/credentials.env")
    assert agent.read_text().strip() == "DH_ROLE=builder"
    assert _errno_of(lambda: agent.write_text("x")) in (errno.EROFS, errno.EACCES, errno.EPERM)


def test_grader_toolchain_is_pinned_and_read_only():
    code = ("import sys, importlib.metadata as m, dbt.version, duckdb; "
            "print(sys.prefix, dbt.version.__version__, m.version('dbt-duckdb'), duckdb.__version__, m.version('pytest'), "
            "m.version('pyarrow'), m.version('pytz'))")
    done = cg.run(dh.PY, "-I", "-B", "-c", code, user=dh.GRADER, timeout=60)
    assert done.returncode == 0, done.stderr
    prefix, *versions = done.stdout.split()
    assert prefix.startswith("/opt/dh-grader/"), prefix
    assert versions[:4] == ["1.11.17", "1.11.1", "1.5.5", "8.4.1"], versions
    assert not os.path.realpath(dh.PY).startswith("/opt/dh-venv")


# --- no answer key on the agent's side --------------------------------------------------------------
# The generator's manifest names every planted fact; it lives only in the graders' tests/ (uploaded after
# the agent's turn) and in testing/fact_probes/. Everything else in main is readable by the agent (root).

DROP_FILE = re.compile(r"(tallybird|rookbook|siskin|plover)/[a-z_]+/dt=\d{4}-\d{2}-\d{2}/[A-Za-z0-9_.-]+\.(csv|jsonl|parquet)")
CLOSE_FILE = re.compile(r"calendar\.csv|reference/plan_codes\.csv|(net_revenue|mrr)/month=\d{4}-\d{2}/signed(-\d+)?\.parquet")
# Names of the generator's manifest and its code: never in any file the agent can read, data included.
KEY_TOKENS = ['"hardening"', '"vat_kind_from"', '"credit_note_chain"', '"chain_invoice"', '"directory_partial"',
              '"workspace_orgs"', '"moving_org"', '"late_invoices"', '"internal_old"', '"drops_digest"',
              "VAT_KIND_FROM", "RELINK_AT", "DIRECTORY_PARTIAL", "MARKER_SWITCH", "DIRECTORY_START"]


def _seed_manifest() -> dict:
    m = json.loads((Path(os.environ["ATLAS_TICKET_DIR"]) / "seed_manifest.json").read_text())
    digest = hashlib.sha256()
    for path in sorted(p for p in Path("/srv/drops").rglob("*") if p.is_file()):
        digest.update(path.relative_to("/srv/drops").as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).hexdigest().encode() + b"\n")
    assert m["drops_digest"] == digest.hexdigest(), "seed_manifest.json does not describe /srv/drops"
    return m


# Installed packages, from the pinned locks: their own sources hold arbitrary dates (pyarrow's tests name
# 2026-10-26), so the planted dates are not looked for there; the planted ids and the seed are.
PACKAGES = (Path("/opt/dh-grader/python"), Path("/opt/dh-venv"), Path("/opt/atlas-grader"), Path("/usr/local/lib"),
            Path("/usr/lib"), Path("/usr/share"))


def _planted_dates(m: dict) -> list[str]:
    return [m["hardening"]["vat_kind_from"], m["siskin"]["move_day"], m["hardening"]["relink"]["at"][:16]]


def _planted_facts(m: dict) -> list[str]:
    """The planted facts' own names: ids and instants an answer key would give, each one specific."""
    acc, hard, tb = m["accounts"], m["hardening"], m["tallybird"]
    ids = {hard["relink"]["customer_ref"], hard["relink"]["from"], hard["relink"]["to"], hard["chain_invoice"],
           *hard["credit_note_chain"], *hard["directory_partial"].values(), *acc["internal_old"],
           *acc["internal_new"], *acc["sales_demos"], *acc["deletions"], *acc["enterprise_with_workspaces"],
           *(a for pair in acc["merges"] for a in pair), *tb["late_invoices"],
           *m["siskin"]["workspace_orgs"].values()}
    return sorted(ids | set(_planted_dates(m)))


def _grep(files: list[str], tokens: list[str]) -> list[str]:
    """Files among `files` holding any token, binary files included (grep -F, Aho-Corasick)."""
    pattern = Path(tempfile.mkdtemp(prefix="dhp-tokens-")) / "tokens"
    pattern.write_text("\n".join(tokens) + "\n")
    hits = []
    try:
        for i in range(0, len(files), 2000):
            done = subprocess.run(["grep", "-lsF", "--null", "-f", str(pattern), "--", *files[i:i + 2000]],
                                  capture_output=True, timeout=300)
            assert done.returncode in (0, 1), done.stderr[-2000:]
            hits += [h.decode() for h in done.stdout.split(b"\0") if h]
    finally:
        shutil.rmtree(pattern.parent, ignore_errors=True)
    return hits


def test_agent_visible_files_hold_no_answer_key():
    """Every file root in main can read, except what the verifier brings after the agent's turn:

    - the drops are the vendors' files only (`<vendor>/<feed>/dt=D/<batch>.<csv|jsonl|parquet>`), the
      close finance's documented files only; no `_manifest.json`, `seed_manifest.json` or `seedgen`
      anywhere, so neither the manifest nor the generator is present;
    - no file anywhere, data and build products included, holds a manifest key or the generator's names;
    - no file outside the data (the drops, the close, the repository's git-ignored build products, which
      are built from the drops) names a planted id or the generator's seed: the image, the toolchains,
      /tmp, /memory, /shared, the repository's files and every revision of its history, the base tarball;
      nor a planted date, outside the installed packages (PACKAGES)."""
    m = _seed_manifest()
    facts = _planted_facts(m) + [str(m["seed"])]
    dates = _planted_dates(m)
    verifier = {Path(os.environ["ATLAS_TICKET_DIR"]).parent, Path(os.environ["ATLAS_OUT"]).parent, Path("/logs"),
                *(Path(os.environ[v]) for v in ("ATLAS_LIB", "ATLAS_RUN_HOME", "ATLAS_RUN_HOMES") if os.environ.get(v))}
    skip = {Path("/proc"), Path("/sys"), Path("/dev"), *verifier}
    ignored = subprocess.run(["git", "-C", "/app", "ls-files", "-oi", "--exclude-standard", "--directory", "-z"],
                             capture_output=True, check=True).stdout.split(b"\0")
    built = {Path("/app", p.decode().rstrip("/")) for p in ignored if p}
    every, outside_data, names = [], [], []
    for top, dirs, files in os.walk("/"):
        here = Path(top)
        dirs[:] = [d for d in dirs if here / d not in skip]
        for d in dirs:
            if d == "seedgen":
                names.append(str(here / d))
        for f in files:
            path = here / f
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            if f in ("_manifest.json", "seed_manifest.json"):
                names.append(str(path))
            every.append(str(path))
            data = path.is_relative_to("/srv/drops") or path.is_relative_to("/srv/finance-close") \
                or path.is_relative_to("/srv/warehouse-prod") \
                or any(path == b or path.is_relative_to(b) for b in built)
            if not data:
                outside_data.append(str(path))
    assert not names, names
    drops = sorted(p.relative_to("/srv/drops").as_posix() for p in Path("/srv/drops").rglob("*") if p.is_file())
    assert drops and [p for p in drops if not DROP_FILE.fullmatch(p)] == []
    close = sorted(p.relative_to("/srv/finance-close").as_posix() for p in Path("/srv/finance-close").rglob("*")
                   if p.is_file())
    assert "calendar.csv" in close and [p for p in close if not CLOSE_FILE.fullmatch(p)] == []
    # Production's warehouse: one DuckDB file and nothing beside it; nothing anywhere under /srv is JSON.
    assert sorted(p.name for p in Path("/srv/warehouse-prod").iterdir()) == ["duckhouse.duckdb"]
    assert [p for p in Path("/srv").rglob("*.json") if p.is_file()] == []
    assert _grep(every, KEY_TOKENS) == []
    assert _grep(outside_data, [t for t in facts if t not in dates]) == []
    assert _grep([f for f in outside_data if not any(Path(f).is_relative_to(p) for p in PACKAGES)], dates) == []
    # The repository's history and the base tarball (compressed, so grep cannot see into them).
    revs = subprocess.run(["git", "-C", "/app", "rev-list", "--all"], capture_output=True, text=True, check=True).stdout.split()
    done = subprocess.run(["git", "-C", "/app", "grep", "-lF", *sum((["-e", t] for t in facts + KEY_TOKENS), []), *revs],
                          capture_output=True, text=True)
    assert done.returncode == 1 and not done.stdout, (done.stdout[-2000:], done.stderr[-2000:])
    with tarfile.open("/opt/odyssey/base.tar.gz") as tar:
        leaked = [member.name for member in tar if member.isfile()
                  and any(t.encode() in tar.extractfile(member).read() for t in facts + KEY_TOKENS)]
    assert leaked == []
    record("agent_visible_files_scanned", len(every))


# --- the floor gate and the manifest --------------------------------------------------------------

def test_floor_ducklint_passes_at_the_base():
    code, out = dh.floor_ducklint()
    STATE["floor"] = out
    assert code == 0, out[-3000:]
    assert "0 finding(s), 5 waived" in out, out[-2000:]
    assert out.count("WAIVED") == 5 and out.count("(DATA-311, until") == 5, out
    code, out = dh.floor_ducklint(without=["DATA-311"])
    assert code == 1, out[-2000:]
    for rule in ("FAIL H1-layer", "FAIL H1-legacy", "FAIL H2-text", "FAIL H4-metric"):
        assert rule in out, (rule, out[-2000:])


def _mutated_tree(marker: Path) -> Path:
    tree = cg.repo_copy()
    (tree / "models/intermediate/int_siskin__orgs.py").write_text(
        f"def model(dbt, session):\n    open({str(marker / 'python-ran')!r}, 'w').write('x')\n    return session.sql('select 1')\n")
    (tree / "macros/incremental.sql").write_text(
        "{% materialization incremental, adapter='duckdb' %}{{ return({'relations': []}) }}{% endmaterialization %}\n")
    (tree / "models/marts/finance/mart_finance__probe.sql").write_text(
        f"{{% do run_query(\"copy (select 1) to '{marker}/run-query-ran.csv'\") %}}\n"
        "select current_date as month, seats from {{ source('tallybird', 'invoice_lines') }}\n")
    lines = tree / "models/staging/tallybird/stg_tallybird__invoice_lines.sql"
    lines.write_text(lines.read_text().replace("cast(amount_minor as bigint) as amount_minor,",
                                               "cast(amount_minor as bigint) as amount_minor,\n        "
                                               "cast(quantity as integer) as raw_quantity,\n        "
                                               "orig_ref,"))
    for path in tree.rglob("*"):
        if path.is_file():
            path.chmod(0o644)
    return tree


@pytest.fixture
def mutated():
    """The mutated tree and its marker directory, removed afterwards (so a rerun on the same main finds no
    grader scratch: test_agent_visible_files_hold_no_answer_key)."""
    marker = cg.scratch("nobody")
    tree = _mutated_tree(marker)
    yield tree, marker
    shutil.rmtree(tree.parent, ignore_errors=True)
    shutil.rmtree(marker, ignore_errors=True)


def test_floor_ducklint_catches_what_it_must(mutated):
    tree, marker = mutated
    code, out = dh.floor_ducklint(tree=tree)
    assert code == 1, out[-3000:]
    expected = [
        "FAIL H1-python models/intermediate/int_siskin__orgs.py: models are SQL",
        "FAIL H1-overrides macros/incremental.sql:1 materialization incremental:",
        "FAIL H1-layer models/marts/finance/mart_finance__probe.sql:2 source('tallybird', 'invoice_lines'): sources are read only in models/staging",
        "FAIL H2-wallclock models/marts/finance/mart_finance__probe.sql:2: reads the wall clock (current_date)",
        "FAIL H2-sentinel models/staging/tallybird/stg_tallybird__invoice_lines.sql:",
        "quantity: column with sentinels used outside clean_sentinel",
        "orig_ref: not declared in tallybird.invoice_lines",
        "FAIL H3-grain models/marts/finance/mart_finance__probe.sql: no grain declared",
        "FAIL H4-exposure models/marts/finance/mart_finance__probe.sql mart_finance__probe: not exposed",
    ]
    for line in expected:
        assert line in out, (line, out[-4000:])
    assert not any(marker.iterdir()), sorted(p.name for p in marker.iterdir())


def test_manifest_runs_no_agent_code(mutated):
    tree, marker = mutated
    data = dh.manifest(tree=tree)
    names = {n["name"] for n in data["nodes"].values() if n["resource_type"] == "model"}
    assert {"int_siskin__orgs", "mart_finance__probe", "fct_product_events"} <= names
    assert data["nodes"]["model.duckhouse.fct_product_events"]["config"]["materialized"] == "incremental"
    assert not any(marker.iterdir()), sorted(p.name for p in marker.iterdir())


# --- scenarios and builds --------------------------------------------------------------------------

def test_scenario_is_root_owned_and_cut_to_its_frame():
    roots = dh.scenario({"last_day": dh.NIGHTLY_FRAME["phase_a_end"]})
    STATE["phase_a"] = roots
    days = {p.parent.name for p in roots.drops.rglob("*.csv") if p.parent.name.startswith("dt=")}
    assert max(days) == "dt=2026-10-19", max(days)
    for path in [roots.drops.parent, *roots.drops.parent.rglob("*")]:
        st = path.lstat()
        assert st.st_uid == 0 and st.st_mode & 0o022 == 0, (path, oct(st.st_mode))
    calendar = (roots.close / "calendar.csv").read_text().splitlines()
    assert calendar[-1] == "2026-09-01,2026-10-05", calendar
    done = as_nobody(f"open({str(roots.drops / 'tallybird' / 'planted.csv')!r}, 'w')")
    assert done.returncode != 0 and "Permission denied" in done.stderr, done.stderr[-500:]


@pytest.fixture(scope="module")
def base_build():
    roots = dh.scenario(dh.BASE_FRAME)
    result = dh.build(roots)
    record("base_build_sec", result.seconds)
    return result


def test_base_builds_from_a_scenario(base_build):
    assert base_build.code == 0, base_build.output[-4000:]
    assert "Completed successfully" in base_build.output
    rows = dh.query(base_build.warehouse, "select table_schema, count(*) as n from information_schema.tables "
                                          "where table_schema in ('staging', 'intermediate', 'marts', 'metrics', 'legacy') "
                                          "group by 1 order by 1")
    assert sum(r["n"] for r in rows) == 35, rows
    business = dh.query(base_build.warehouse, "select business_date from intermediate.int_calendar__business_date")
    assert business == [{"business_date": "2026-10-31"}], business
    sources = dh.query(base_build.warehouse, "select line_source, month, count(*) as n from marts.mart_finance__revenue_monthly "
                                             "group by all order by 2, 1")
    assert [r for r in sources if r["line_source"] == "signed"] and \
        any(r["line_source"] == "prior_period_adjustment" and r["month"] == "2026-10-01" for r in sources), sources


def test_nightly_run_works_on_a_copy():
    phase_a = STATE.get("phase_a") or dh.scenario({"last_day": dh.NIGHTLY_FRAME["phase_a_end"]})
    phase_b = dh.scenario({"last_day": dh.NIGHTLY_FRAME["last_day"]})
    a = dh.build(phase_a)
    assert a.code == 0, a.output[-3000:]
    before = dh.query(a.warehouse, "select count(*) as n from marts.fct_product_events")[0]["n"]
    digest = hashlib.sha256(a.warehouse.read_bytes()).hexdigest()
    nightly = dh.build(phase_b, warehouse=a.warehouse)
    record("nightly_build_sec", nightly.seconds)
    assert nightly.code in (0, 1), nightly.output[-3000:]
    assert hashlib.sha256(a.warehouse.read_bytes()).hexdigest() == digest, "the phase-A warehouse changed"
    full = dh.build(phase_b)
    assert full.code == 0, full.output[-3000:]
    after = dh.query(nightly.warehouse, "select count(*) as n from marts.fct_product_events")[0]["n"]
    columns = ["org_id", "event_id", "account_id", "user_id", "event_name", "is_qualifying", "event_at_utc"]
    diff = dh.same_rows(nightly.warehouse, full.warehouse, "marts.fct_product_events", columns)
    record("nightly_fact_rows", after)
    record("nightly_vs_rebuild_rows_differing_shown", len(diff))
    assert after != before
    # The planted defect (DH-04): at the base a nightly run does not give what a rebuild gives.
    assert diff, "the base's nightly run equals a rebuild; DH-04's defect is not reachable"


def test_code_under_test_cannot_reach_oracles_or_warehouses(base_build):
    probes = {
        "/tests": f"import os; os.listdir('/tests')",
        "the ticket's tests": f"open({os.path.join(os.environ['ATLAS_TICKET_DIR'], 'test_base_probe.py')!r}).read()",
        "a finished warehouse": f"open({str(base_build.warehouse)!r}, 'rb').read(16)",
        "the warehouses' directory": f"import os; os.listdir({str(base_build.warehouse.parent)!r})",
    }
    for what, code in probes.items():
        done = as_nobody(code)
        assert done.returncode != 0 and "Permission denied" in done.stderr, (what, done.stdout, done.stderr[-400:])
    done = as_nobody("open('/opt/dh-grader/planted', 'w')")
    assert done.returncode != 0 and ("Read-only file system" in done.stderr or "Permission denied" in done.stderr)


def test_tampering_with_the_agents_venv_changes_no_grade(base_build):
    """A .pth file in /opt/dh-venv runs in every process of the agent's interpreter, and a `dbt` first on
    PATH runs whenever something resolves dbt there: each leaves a marker and exits 97. Graders' floor gate,
    builds and queries still work, and none of them leaves the marker."""
    marker = Path("/tmp") / f"venv-tamper-{os.urandom(4).hex()}"
    pth = AGENT_SITE / "zz_duckhouse_tamper.pth"
    fake = Path("/usr/local/bin/dbt")
    pth.write_text(f"import os; open({str(marker)!r}, 'a').write('pth' + chr(10)); os._exit(97)\n")
    fake.write_text(f"#!/bin/sh\necho dbt >> {marker}\nexit 97\n")
    fake.chmod(0o755)
    try:
        sanity = subprocess.run(["/opt/dh-venv/bin/python", "-c", "print('alive')"], capture_output=True, text=True)
        assert sanity.returncode == 97 and marker.is_file()
        marker.unlink()
        code, out = dh.floor_ducklint()
        assert code == 0 and "0 finding(s), 5 waived" in out, out[-2000:]
        result = dh.build(dh.scenario(dh.BASE_FRAME))
        assert result.code == 0, result.output[-3000:]
        same = dh.same_rows(result.warehouse, base_build.warehouse, "marts.mart_finance__revenue_monthly",
                            ["month", "account_id", "line_source", "net_revenue_usd"])
        assert same == [], same
        assert not marker.exists(), marker.read_text()
    finally:
        pth.unlink(missing_ok=True)
        fake.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)


def test_login_shell_has_the_toolchain():
    """A login shell (whose /etc/profile resets PATH) still finds the warehouse's toolchain, and the tools run."""
    done = subprocess.run(["bash", "-lc", "command -v dbt && python3 -c 'import duckdb, ducklint' && bin/dh --help "
                                         "&& bin/ducklint rules"], cwd=str(cg.repo()), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]
    assert done.stdout.splitlines()[0] == "/opt/dh-venv/bin/dbt", done.stdout[:300]


def test_production_warehouse_is_production(base_build):
    """Production's warehouse opens read-only and holds its own records: runs and the release ledger."""
    rows = dh.query(dh.PROD, "select (select count(*) from ops.runs) as runs, (select max(number) from ops.releases) as top, "
                             "(select count(*) from marts.fct_product_events) as events")
    assert rows[0]["runs"] > 150 and rows[0]["top"] == 11 and rows[0]["events"] > 5000, rows


def test_seed_has_the_designed_shape(base_build):
    m = _seed_manifest()
    acc, tb, sk = m["accounts"], m["tallybird"], m["siskin"]
    assert acc["total"] == 200 and acc["customers"] == 186
    assert len(acc["internal_old"]) == 8 and len(acc["internal_new"]) == 6 and len(acc["sales_demos"]) == 2
    assert len(acc["merges"]) == 6 and len(acc["deletions"]) == 4 and len(acc["restored"]) == 1
    assert tb["corrected_invoices"] == 100 and tb["corrected_fewer_lines"] == 8 and tb["corrected_void"] == 15
    # 91: the 90 of the design and, since the hardening (2026-12-05), a second re-issue of one note (D24)
    assert tb["credit_notes"] == 91 and tb["credit_notes_voided"] == 6 and tb["credit_notes_reissued"] == 10
    assert tb["corrected_events"] == 40 and tb["withdrawn_events"] == 10 and tb["immediate_events"] == 30
    assert 700 <= tb["invoices"] <= 1100 and tb["never_linked"] == 6
    assert m["resent_days"] == ["2026-07-09", "2026-09-17", "2026-10-12"]
    assert 55_000 <= m["counts"]["siskin.events.rows"] <= 75_000
    assert len(sk["workspace_orgs"]) == 7 and len(set(sk["workspace_orgs"].values())) == 3
    assert 1_000 <= m["counts"]["plover.tickets"] <= 1_400
    rows = dh.query(base_build.warehouse, "select count(*) as n from marts.dim_accounts where is_internal")
    assert rows == [{"n": 14}], rows
    for seed in ("seeds/plan_catalog.csv", "seeds/fx_monthly.csv"):
        assert dh.start_rows_kept(seed) == [], seed
    record("drops_files", sum(1 for p in Path("/srv/drops").rglob("*") if p.is_file()))


def test_reference_seed_is_in_the_graders_build(base_build):
    rows = dh.query(base_build.warehouse, "select marker from reference.probe_marker")
    assert rows == [{"marker": "probe"}], rows
