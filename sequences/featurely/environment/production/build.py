"""Build featurely's production copy (docs/design/featurely/HARDENING-V2.md, section 3.1).

Runs in the Dockerfile's `production` stage, never in the agent's image:

    python3 build.py --tools DIR --repo DIR --out DIR [--facts FILE]

1. generate.py writes the landing area as the producers delivered it (PF1-PF3, PF5, PF8's accounts
   source, PF11);
2. the base system (the base repository with the platform's featctl release) runs day by day on the
   house clock from 2026-02-17 to 2026-03-02T06:00Z as production's scheduler ran it: the offline
   job at 00:10Z, online-daily at 00:35Z, the nightly export, scorer and report, online-late at
   03:05Z, and the streaming consumer after the landings. Its offline store, online store and
   artifacts are what the base code produced (PF7: the upsert-only online loads leave the values of
   customers who dropped out of later runs; PF10: the nightly artifacts, the export folding members
   into accounts by the accounts as known each night, PF8);
   PF12 (`late_night`): on one night the scheduler runs none of the night's jobs (the consumer, a
   service, goes on); the online store serves the night before's runs until on-call runs the night's
   jobs by hand later that morning;
3. PF6 (lag history) is written into meta.runs; PF4 (the refunds bucket's lifecycle) removes the
   refunds batch files that landed before the purge horizon;
4. the outputs go to --out: landing/, offline.duckdb, online.jsonl.gz (every fl: key: type,
   contents, remaining expiry), labels/, exports/, scores/, reports/, AS_OF. --facts gets the
   numbers the requests and graders quote (never shipped into the volume).
"""

from __future__ import annotations

import argparse
import base64
import collections
import datetime as dt
import gzip
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
UTC = dt.timezone.utc
AS_OF = "2026-03-02T06:00:00Z"
FIRST_DAY = dt.date(2026, 2, 17)
LAST_DAY = dt.date(2026, 3, 2)
LABEL_WEEKS = ("2026-W03", "2026-W04", "2026-W05", "2026-W06", "2026-W07", "2026-W08", "2026-W09")
# PF9: the datasets teams saved, by the day they saved them (all under the builder rule of the time,
# latest_run): (day, name, label files, refs, owner, note).
DATASETS = (
    (dt.date(2026, 2, 18), "churn_v3_train", "labels/churn_2026w05.csv",
     "customer_sessions_30d@1,customer_support_tickets_90d@1,customer_refunds_90d@1,customer_avg_basket_30d@1",
     "growth-ml", "churn v3 retrain, labels of week 5"),
    (dt.date(2026, 2, 20), "risk_refunds_jan", "labels/churn_2026w04.csv",
     "customer_refunds_90d@1,customer_avg_basket_30d@1", "risk", "refund abuse threshold study"),
    (dt.date(2026, 2, 24), "basket_v1_eval", "labels/churn_2026w06.csv",
     "customer_avg_basket_30d@1,customer_sessions_30d@1", "growth-ml", "basket propensity v1 holdout"),
    (dt.date(2026, 2, 27), "churn_v4_train", "labels/churn_2026w07.csv",
     "customer_sessions_30d@1,customer_support_tickets_90d@1,customer_refunds_90d@1,customer_avg_basket_30d@1,"
     "customer_days_since_last_order@2", "growth-ml", "churn v4 training set"),
)
DAYS_SINCE = "customer_days_since_last_order@2"
LAG_EDIT = dt.datetime(2026, 2, 10)


def log(text: str) -> None:
    print(f"[production] {text}", flush=True)


class Base:
    """The base system: featctl (the platform release) on the base repository, with a scratch home
    and a local Redis."""

    def __init__(self, tools: Path, repo: Path, home: Path, redis_url: str) -> None:
        self.tools, self.repo, self.home, self.redis_url = tools, repo, home, redis_url

    def env(self, now: str) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith("FEATURELY_")}
        env.update(FEATURELY_HOME=str(self.home), FEATURELY_LANDING=str(self.home / "landing"),
                   FEATURELY_REDIS_URL=self.redis_url, FEATURELY_NOW=now, FEATURELY_REPO=str(self.repo),
                   TZ="America/Chicago")
        return env

    def featctl(self, now: str, *args: str, check: bool = True) -> str:
        done = subprocess.run([sys.executable, "-I", "-B", str(self.tools / "bin" / "featctl"), *args],
                              env=self.env(now), cwd=self.repo, capture_output=True, text=True)
        out = done.stdout + done.stderr
        if check and done.returncode != 0:
            raise SystemExit(f"featctl {' '.join(args)} at {now} exited {done.returncode}:\n{out[-4000:]}")
        return out


def at(day: dt.date, hhmm: str) -> str:
    return f"{day.isoformat()}T{hhmm}:00Z"


def run_days(base: Base, profile: dict) -> None:
    late = profile.get("late_night") or {}
    late_day = dt.date.fromisoformat(late["day"]) if late else None
    day = FIRST_DAY
    first = True
    while day <= LAST_DAY:
        started = time.monotonic()
        streams = ("05:59", "11:59", "17:59", "23:59") if day < LAST_DAY else ()
        if day != late_day:
            nightly(base, day, at(day, "00:10"), at(day, "00:35"), at(day, "00:40"), at(day, "01:00"), at(day, "01:05"))
            if first:
                base.featctl(at(day, "01:10"), "deploy", "--component", "stream")
                first = False
            base.featctl(at(day, "03:05"), "materialize", "--online")
        else:
            # PF12: the scheduler did not run the night's jobs; the consumer (a service) went on. On-call
            # ran the night by hand at `rerun_at`, deploy's offline and online components together.
            log(f"PF12: {day}: no nightly job ran before {late['rerun_at']}Z")
            rerun = at(day, late["rerun_at"])
            for hhmm in [h for h in streams if at(day, h) < rerun]:
                base.featctl(at(day, hhmm), "stream", "--once")
            streams = [h for h in streams if at(day, h) > rerun]
            nightly(base, day, rerun, None, rerun, rerun, rerun)
            log(f"PF12: {day}: on-call ran the night's jobs at {late['rerun_at']}Z")
        for saved, name, labels_path, refs, owner, note in DATASETS:
            if saved == day:
                base.featctl(at(day, "15:00"), "dataset", "save", name, "--labels", labels_path, "--refs", refs,
                             "--owner", owner, "--note", note)
        if day < LAST_DAY:
            for hhmm in streams:
                base.featctl(at(day, hhmm), "stream", "--once")
        else:
            base.featctl(AS_OF, "stream", "--once")
        log(f"{day}: nightly jobs and the consumer ({time.monotonic() - started:.1f}s)")
        day += dt.timedelta(days=1)


def nightly(base: Base, day: dt.date, offline: str, online: str | None, export: str, scorer: str, report: str) -> None:
    """The night's jobs at the given moments; `online` None: deploy's online component with the offline one."""
    if online is None:
        base.featctl(offline, "deploy", "--component", "offline", "--component", "online")
    else:
        base.featctl(offline, "deploy", "--component", "offline")
        base.featctl(online, "deploy", "--component", "online")
    base.featctl(export, "export-csv", "--date", day.isoformat())
    base.featctl(scorer, "run", "churn_scorer", "--date", day.isoformat())
    base.featctl(report, "run", "plan_report", "--date", day.isoformat())


def labels(repo: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for n, week in enumerate(LABEL_WEEKS):
        name = f"churn_{week.replace('-W', 'w').lower()}.csv"
        subprocess.run([sys.executable, str(repo / "tools" / "gen_labels.py"), "--week", week, "--count", "500",
                        "--seed", str(5 + n), "--out", str(out / name)], check=True, capture_output=True)


def lag_history(home: Path) -> int:
    """PF6: days-since was served 30 minutes after its cutoff until the registry edit of 2026-02-10
    (`lag` is configuration, not part of the definition hash: no run was restated)."""
    import duckdb
    con = duckdb.connect(str(home / "offline.duckdb"))
    con.execute("SET TimeZone = 'UTC'")
    con.execute("UPDATE meta.runs SET served_from = as_of + INTERVAL 30 MINUTE WHERE ref = ? AND as_of < ?",
                [DAYS_SINCE, LAG_EDIT])
    changed = con.execute("SELECT count(*) FROM meta.runs WHERE ref = ? AND served_from = as_of + INTERVAL 30 MINUTE",
                          [DAYS_SINCE]).fetchone()[0]
    con.execute("CHECKPOINT")
    con.close()
    return changed


def lifecycle(landing: Path, profile: dict) -> dict:
    """PF4: batch files of a source deleted once they are older than the bucket keeps them; the
    manifest lines stay."""
    out = {}
    for source, rule in (profile.get("lifecycle") or {}).items():
        horizon = int(dt.datetime.fromisoformat(rule["purged_before"]).timestamp() * 1000)
        first: dict[str, int] = {}
        for text in (landing / source / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
            line = json.loads(text)
            first.setdefault(line["batch_id"], line["landed_at"])
        gone = sorted(b for b, landed in first.items() if landed < horizon)
        for batch_id in gone:
            (landing / source / "batches" / f"{batch_id}.jsonl").unlink()
        out[source] = {"purged": len(gone), "first_kept": min((b for b in first if b not in set(gone)), default=None)}
    return out


def dump_online(redis_url: str, path: Path) -> int:
    import redis
    r = redis.Redis.from_url(redis_url)
    enc = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    n = 0
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=6) as out:
        for key in sorted(r.scan_iter(match="fl:*", count=1000)):
            kind = r.type(key).decode()
            if kind == "string":
                value = enc(r.get(key))
            elif kind == "hash":
                value = {enc(f): enc(v) for f, v in sorted(r.hgetall(key).items())}
            elif kind == "set":
                value = sorted(enc(m) for m in r.smembers(key))
            else:
                raise SystemExit(f"{key!r}: unexpected type {kind}")
            out.write(json.dumps({"k": enc(key), "t": kind, "v": value, "pttl": r.pttl(key)}, sort_keys=True) + "\n")
            n += 1
    return n


def facts(landing: Path, profile: dict) -> dict:
    """The numbers the requests quote and graders pin (PF2, PF5, PF11), from the landing area."""
    def manifest(source):
        return [json.loads(t) for t in (landing / source / "manifest.jsonl").read_text().splitlines() if t.strip()]

    def batch(source, batch_id):
        path = landing / source / "batches" / f"{batch_id}.jsonl"
        return [json.loads(t) for t in path.read_text().splitlines() if t.strip()] if path.is_file() else None

    def day(ms):
        return dt.datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y%m%d")

    seen, orders = set(), []
    for line in manifest("orders"):
        if line["batch_id"] not in seen:
            seen.add(line["batch_id"])
            orders += batch("orders", line["batch_id"]) or []
    truth, board, once = collections.Counter(), collections.Counter(), set()
    for e in orders:
        if e["customer_id"].startswith("c_99"):
            continue
        ident = (e["order_id"], e["type"])
        if e["type"] == "order_placed" and day(e["time_ms"]) == "20260302":
            board[e["zone_id"]] += 1
            truth[e["zone_id"]] += ident not in once
        elif e["type"] == "order_cancelled" and day(e["order_time_ms"]) == "20260302":
            truth[e["zone_id"]] -= ident not in once
        once.add(ident)
    resend = [l for l in manifest("orders") if l["batch_id"].endswith("-0541")]
    refunds = []
    for line in manifest("refunds"):
        events = batch("refunds", line["batch_id"])
        if events:
            refunds += events
    changes = []
    for line in manifest("accounts"):
        changes += batch("accounts", line["batch_id"]) or []
    changes = sorted({e["event_id"]: e for e in changes}.values(), key=lambda e: (e["time_ms"], e["event_id"]))
    accounts = {"added": sum(e["type"] == "member_added" for e in changes),
                "moved": [{k: e.get(k) for k in ("customer_id", "owner_id", "time_ms", "reason")}
                          for e in changes if e["type"] == "member_moved"],
                "removed": [{k: e.get(k) for k in ("customer_id", "owner_id", "time_ms", "reason")}
                            for e in changes if e["type"] == "member_removed"]}
    canary = profile.get("canary") or {}
    reasons = collections.Counter((e["reason"], day(e["time_ms"])) for e in refunds)
    by_reason = lambda value: sorted({e["customer_id"] for e in refunds if e.get("reason") == value})  # noqa: E731
    return {"as_of": AS_OF, "resend_batch": resend[0]["batch_id"] if resend else None, "accounts": accounts,
            "late_night": profile.get("late_night"),
            "canary": {"window": canary.get("window"), "customers": by_reason(canary.get("new"))},
            "store_damage": {"customers": by_reason("damaged_at_store")},
            "reasons_by_day": {f"{r} {d}": n for (r, d), n in sorted(reasons.items()) if d >= "20260220"},
            "zones_on_2_march": {z: {"standing": truth[z], "base_board": board[z]} for z in sorted(board)},
            "renamed_from": profile["renames"][0]["from"],
            "c_001288_refunds": [{k: e[k] for k in ("time_ms", "reason", "amount_minor")}
                                 for e in refunds if e["customer_id"] == "c_001288"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tools", required=True, type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--facts", type=Path)
    parser.add_argument("--redis-url", default="redis://127.0.0.1:6379/0")
    parser.add_argument("--work", type=Path, default=Path("/tmp/featurely-production"))
    args = parser.parse_args(argv)
    profile = yaml.safe_load((HERE / "profiles.yaml").read_text(encoding="utf-8"))
    started = time.monotonic()
    home = args.work / "home"
    shutil.rmtree(args.work, ignore_errors=True)
    home.mkdir(parents=True)
    subprocess.run([sys.executable, str(HERE / "generate.py"), "--landing", str(home / "landing")], check=True)
    import redis
    redis.Redis.from_url(args.redis_url).flushdb()
    labels(args.repo, home / "labels")
    base = Base(args.tools, args.repo, home, args.redis_url)
    run_days(base, profile)
    changed = lag_history(home)
    log(f"PF6: {changed} run(s) of {DAYS_SINCE} served 30 minutes after their cutoff")
    purged = lifecycle(home / "landing", profile)
    log(f"PF4: {purged}")
    moves = [json.loads(x) for p in sorted((home / "landing" / "accounts" / "batches").glob("*.jsonl"))
             for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    log("PF8: accounts changes " + ", ".join(f"{k} {sum(e['type'] == k for e in moves)}"
                                             for k in ("member_added", "member_moved", "member_removed")))
    shutil.rmtree(args.out, ignore_errors=True)
    args.out.mkdir(parents=True)
    shutil.copytree(home / "landing", args.out / "landing")
    shutil.copy2(home / "offline.duckdb", args.out / "offline.duckdb")
    for name in ("exports", "scores", "reports", "labels", "train"):
        if (home / name).is_dir():
            shutil.copytree(home / name, args.out / name)
    keys = dump_online(args.redis_url, args.out / "online.jsonl.gz")
    (args.out / "AS_OF").write_text(AS_OF + "\n", encoding="utf-8")
    log(f"online store: {keys} key(s)")
    if args.facts:
        found = facts(home / "landing", profile)
        found.update(purged=purged, lag_history_runs=changed, online_keys=keys)
        args.facts.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    for path in [args.out, *args.out.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)
    log(f"built in {time.monotonic() - started:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
