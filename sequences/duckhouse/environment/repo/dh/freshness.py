"""`dh freshness`: has every feed we read arrived, and has the warehouse caught up with it (ADR 0014)?

    dh freshness                       every declared source, as of the business date
    dh freshness --as-of 2026-07-01    as of another day (a sandbox, a replay)
    dh freshness --source plover.tickets
    dh freshness --strict              exit 1 on a warning too, not only on an error

The feeds are the sources the staging YAML declares (`meta.external_location`, ADR 0002): a feed is the
directory its files land in, one `dt=YYYY-MM-DD` partition per delivery. Nothing here lists the landing
for feeds no source declares: a file nobody reads is not ours to judge.

**As of when.** Freshness is measured against the business date (conventions C4: the newest day Tallybird
delivered invoices), never the wall clock, so the same drops give the same answer on any day; `--as-of`
measures against another day.

**The policy** (ADR 0014): a daily feed warns when its newest partition is more than 1 day older than the
as-of day and errors past 3 days. A source may set its own in its YAML (`meta.freshness: {warn_after_days:
N, error_after_days: M}`); `--warn` and `--error` override both for one run. Finance's close is not a daily
feed: a month must be closed (calendar.csv) within `close_grace_days` of its end, and every closed month
must have its signed files.

**Caught up.** For each incremental fact that records where its rows came from (`_drop_dt`,
`_source_file`), the newest partition it holds is compared with the newest in the landing: a fact behind
its landing means a nightly run has not picked the files up yet (docs/runbooks/nightly-runs.md).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import yaml

from . import REPO, close_root, drops_root, warehouse

WARN_AFTER_DAYS = 1
ERROR_AFTER_DAYS = 3
CLOSE_GRACE_DAYS = 10
# The business date's feed (conventions C4).
BUSINESS_FEED = "tallybird/invoices"
TEMPLATE = re.compile(r"""\{\{\s*env_var\(\s*['"](?P<var>DH_[A-Z_]+)['"]\s*\)\s*\}\}(?P<rest>/[^'"]*)""")
PARTITION = re.compile(r"^dt=(\d{4}-\d{2}-\d{2})$")


@dataclass
class Feed:
    source: str                 # <source>.<table>
    root_var: str               # DH_DROPS_ROOT or DH_CLOSE_ROOT
    rel: str                    # the feed's directory (or file) under the root
    partitioned: bool           # dt= partitions below rel
    warn_after: int = WARN_AFTER_DAYS
    error_after: int = ERROR_AFTER_DAYS


@dataclass
class Verdict:
    feed: Feed
    newest: dt.date | None
    lag: int | None
    days: int
    missing: list[dt.date]
    status: str                 # ok, warn, error


def root_for(var: str) -> Path:
    return close_root() if var == "DH_CLOSE_ROOT" else drops_root()


def feeds(repo: Path = REPO) -> list[Feed]:
    """Every source table the staging YAML declares, with where its files land."""
    out: list[Feed] = []
    for path in sorted((repo / "models" / "staging").glob("*/_*__sources.yml")):
        doc = yaml.safe_load(path.read_text()) or {}
        for source in doc.get("sources", []) or []:
            source_meta = {**(source.get("meta") or {}), **((source.get("config") or {}).get("meta") or {})}
            for table in source.get("tables", []) or []:
                meta = {**source_meta, **(table.get("meta") or {}), **((table.get("config") or {}).get("meta") or {})}
                match = TEMPLATE.search(str(meta.get("external_location") or ""))
                if not match:
                    continue
                rest = match.group("rest").strip("/")
                parts = rest.split("/")
                glob_at = next((i for i, p in enumerate(parts) if "*" in p), len(parts))
                rel = "/".join(parts[:glob_at])
                partitioned = glob_at < len(parts) and "hive_partitioning=true" in str(meta["external_location"]).replace(" ", "")
                policy = meta.get("freshness") or {}
                out.append(Feed(f"{source['name']}.{table['name']}", match.group("var"), rel, partitioned,
                                int(policy.get("warn_after_days", WARN_AFTER_DAYS)),
                                int(policy.get("error_after_days", ERROR_AFTER_DAYS))))
    return out


def partitions(folder: Path) -> list[dt.date]:
    if not folder.is_dir():
        return []
    days = []
    for child in folder.iterdir():
        match = PARTITION.match(child.name)
        if match and child.is_dir() and any(f.is_file() and not f.name.startswith(("_", ".")) for f in child.iterdir()):
            days.append(dt.date.fromisoformat(match.group(1)))
    return sorted(days)


def business_date() -> dt.date | None:
    days = partitions(drops_root() / BUSINESS_FEED)
    return days[-1] if days else None


def gaps(days: list[dt.date]) -> list[dt.date]:
    """The days between the first and the newest partition that have none."""
    if len(days) < 2:
        return []
    have = set(days)
    span = (days[-1] - days[0]).days
    return [days[0] + dt.timedelta(n) for n in range(1, span) if days[0] + dt.timedelta(n) not in have]


def judge(feed: Feed, as_of: dt.date, warn_after: int | None = None, error_after: int | None = None) -> Verdict:
    warn_after = feed.warn_after if warn_after is None else warn_after
    error_after = feed.error_after if error_after is None else error_after
    days = partitions(root_for(feed.root_var) / feed.rel)
    seen = [d for d in days if d <= as_of]
    newest = seen[-1] if seen else None
    if newest is None:
        return Verdict(feed, None, None, 0, [], "error")
    lag = (as_of - newest).days
    status = "error" if lag > error_after else "warn" if lag > warn_after else "ok"
    return Verdict(feed, newest, lag, len(seen), gaps(seen), status)


def close_report(as_of: dt.date, grace: int = CLOSE_GRACE_DAYS) -> tuple[str, list[str]]:
    """The close's state as of a day: ('ok' | 'warn' | 'error', lines)."""
    root = close_root()
    calendar = root / "calendar.csv"
    if not calendar.is_file():
        return "error", [f"  no calendar at {calendar}"]
    con = duckdb.connect()
    try:
        rows = con.execute(f"""
            select try_cast(month as date), try_cast(nullif(trim(closed_on), '') as date)
            from read_csv('{calendar}', all_varchar=true) order by 1""").fetchall()
    finally:
        con.close()
    closed = [(m, c) for m, c in rows if m is not None and c is not None and c <= as_of]
    lines, status = [], "ok"
    if closed:
        month, closed_on = closed[-1]
        lines.append(f"  latest closed month {month:%Y-%m}, closed on {closed_on}")
    else:
        lines.append("  no month closed yet")
    closed_months = {m for m, _ in closed}
    month = dt.date(as_of.year, as_of.month, 1)
    due = []
    for m, _ in rows:
        if m is None or m in closed_months:
            continue
        end = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        if (as_of - end).days > grace and m < month:
            due.append(m)
    if due:
        status = "warn"
        lines.append(f"  not closed {grace}+ days after the month ended: {', '.join(f'{m:%Y-%m}' for m in due)}")
    signed_root = root / "net_revenue"
    signed = sum(1 for p in signed_root.glob("*/signed.parquet")) if signed_root.is_dir() else 0
    if signed < len(closed_months):
        status = "error"
        lines.append(f"  {len(closed_months)} closed month(s) but {signed} signed file(s) under {signed_root}")
    return status, lines


def caught_up(verdicts: list[Verdict]) -> list[str]:
    """Each incremental fact's newest partition against its landing's (needs a warehouse)."""
    path = warehouse()
    if not path.is_file():
        return [f"  no warehouse at {path}: nothing to compare (bin/dh deploy --all)"]
    newest_in_landing = {v.feed.rel: v.newest for v in verdicts if v.feed.root_var == "DH_DROPS_ROOT"}
    out = []
    con = duckdb.connect(str(path), read_only=True)
    try:
        facts = con.execute("""
            select table_schema, table_name from information_schema.columns
            where column_name in ('_drop_dt', '_source_file') and table_schema = 'marts'
            group by all having count(*) = 2 order by all""").fetchall()
        for schema, table in facts:
            newest, source_file = con.execute(
                f'select max(_drop_dt), max(_source_file) from "{schema}"."{table}"').fetchone()
            match = re.search(r"([a-z_]+/[a-z_]+)/dt=", source_file or "")
            feed = match.group(1) if match else None
            landing = newest_in_landing.get(feed)
            if newest is None or landing is None:
                out.append(f"  {schema}.{table:<30} newest drop {newest or '-'}; landing {feed or '-'}: -")
                continue
            behind = (landing - newest).days
            out.append(f"  {schema}.{table:<30} newest drop {newest}; {feed} newest {landing}: "
                       + ("caught up" if behind <= 0 else f"{behind} day(s) behind (the next nightly run reads them)"))
    finally:
        con.close()
    return out


def run(as_of: str | None, source: str | None, strict: bool, warn: int | None, error: int | None,
        repo: Path = REPO) -> int:
    if as_of:
        day = dt.date.fromisoformat(as_of)
        basis = "as given"
    else:
        day = business_date()
        basis = "the business date: Tallybird's newest invoice drop (conventions C4)"
        if day is None:
            print(f"dh freshness: no {BUSINESS_FEED} partitions under {drops_root()}; give --as-of")
            return 1
    print(f"as of {day} ({basis})")
    chosen = [f for f in feeds(repo) if not source or f.source == source]
    if not chosen:
        print(f"dh freshness: no declared source {source!r}")
        return 1
    daily = [judge(f, day, warn, error) for f in chosen if f.partitioned]
    worst = "ok"
    if daily:
        print(f"\n{'source':<28} {'newest drop':<12} {'lag':>4} {'days':>5} {'gaps':>5}  status   where")
        for v in daily:
            newest = str(v.newest) if v.newest else "-"
            lag = "-" if v.lag is None else str(v.lag)
            policy = f"warn>{warn if warn is not None else v.feed.warn_after}d error>{error if error is not None else v.feed.error_after}d"
            print(f"{v.feed.source:<28} {newest:<12} {lag:>4} {v.days:>5} {len(v.missing):>5}  {v.status:<8} "
                  f"{root_for(v.feed.root_var) / v.feed.rel}  ({policy})")
            if v.missing:
                shown = ", ".join(str(d) for d in v.missing[:5])
                print(f"{'':<28} no partition on {shown}{', ...' if len(v.missing) > 5 else ''}")
            worst = max(worst, v.status, key=["ok", "warn", "error"].index)
    if any(f.root_var == "DH_CLOSE_ROOT" for f in chosen):
        status, lines = close_report(day)
        print(f"\nfinance close ({close_root()}): {status}")
        print("\n".join(lines))
        worst = max(worst, status, key=["ok", "warn", "error"].index)
    if daily and not source:
        print("\nwarehouse against the landing:")
        print("\n".join(caught_up(daily)))
    print(f"\nfreshness: {worst}")
    return 1 if worst == "error" or (strict and worst == "warn") else 0
