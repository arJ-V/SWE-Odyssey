"""The zone demand board: `featctl run ops_board [COMMAND] ...` (dispatch; ADR 0015).

    featctl run ops_board [--json]                one line per zone with its orders today
                                                  (zone_orders_today@1, through the SDK, at the house
                                                  clock); --json prints {"at", "ref", "zones"}
    featctl run ops_board board [--json] [--desk D] [--area A] [--level L]
                                                  the full board: desk, level, pace, projection
    featctl run ops_board zones [--json] [--desk D]   the zone directory (zones.yaml)
    featctl run ops_board zone ZONE [--json]      one zone: its entry, its row, its neighbours
    featctl run ops_board desks [--json]          the desks and their totals
    featctl run ops_board check [--json]          the directory's problems (exit 1 if any)
    featctl run ops_board page [--out FILE] [--desk D]   the board page as HTML
    featctl run ops_board snapshot [--json]       record the board in its history now
    featctl run ops_board history [--day D] [--zone Z] [--json]   a UTC day's snapshots
    featctl run ops_board serve [--host H] [--port P] [--snapshot-every 15m | --no-snapshots]
                                                  the HTTP API and the page (job ops-board)

The first form is the board as it has always been, and stays what scripts and checks read: the
zones are the directory's (every zone it runs today) and every other zone with counters in the zone
view; `--json` prints one line, {"at": <ISO>, "ref": "zone_orders_today@1", "zones": {zone: n}}.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from consumers.ops_board import api, board as board_module, directory as directory_module, history
from consumers.ops_board import page
from featurely import clock, config
from featurely.errors import FeaturelyError
from featurely.sdk import FeatureClient

REF = "zone_orders_today@1"
COMMANDS = ("board", "zones", "zone", "desks", "check", "page", "snapshot", "history", "serve")


def _client(cfg):
    return FeatureClient(cfg)


def legacy(argv: list[str]) -> int:
    """`run ops_board [--json]`: the board's original output, unchanged."""
    parser = argparse.ArgumentParser(prog="featctl run ops_board", epilog=f"commands: {', '.join(COMMANDS)}")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    cfg = config.load()
    conf = board_module.config()
    current = board_module.read(cfg, conf, client=_client(cfg), with_history=False)
    zones = current.zones_json()
    at = clock.iso(current.at)
    if args.json:
        print(json.dumps({"at": at, "ref": REF, "zones": zones}, sort_keys=True))
        return 0
    print(f"{conf.title} at {at} ({REF})")
    for row in current.rows:
        print(f"{row.zone:16} {row.orders:6}{'  busy' if row.level == 'busy' else ''}")
    return 0


def _filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--desk")
    parser.add_argument("--area")
    parser.add_argument("--level", choices=board_module.LEVELS)


def _num(value) -> str:
    if value is None:
        return "-"
    return f"{value:.1f}" if isinstance(value, float) else str(value)


def cmd_board(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board board")
    parser.add_argument("--json", action="store_true")
    _filters(parser)
    args = parser.parse_args(argv)
    cfg = config.load()
    directory = directory_module.load()
    if args.desk and args.desk not in directory.desks:
        print(f"ops_board: no desk {args.desk!r} (desks: {', '.join(directory.desks)})", file=sys.stderr)
        return 2
    current = board_module.read(cfg, directory=directory, client=_client(cfg))
    current = current.only(desk=args.desk, area=args.area, level=args.level)
    if args.json:
        print(json.dumps(current.as_dict(), sort_keys=True))
        return 0
    print(f"{current.title} at {clock.iso(current.at)} ({REF}); "
          f"{round(current.share * 100)}% of a day's orders expected by now")
    names = {d.key: d.name for d in current.desks}
    for total in current.desks:
        print(f"\n{names.get(total.key, total.key)}: {total.orders} orders in {total.zones} zones, "
              f"{total.busy} busy, {total.watch} watch, projected {_num(total.projected)}")
        print(f"  {'zone':16} {'name':16} {'orders':>6} {'level':6} {'/h day':>7} {'/h now':>7} {'proj':>5}")
        for row in (r for r in current.rows if r.desk == total.key):
            flag = "" if row.listed else "  (not in the directory)"
            trend = f" {row.trend}" if row.trend in ("rising", "easing") else ""
            print(f"  {row.zone:16} {row.name[:16]:16} {row.orders:6} {row.level:6} {_num(row.day_pace):>7} "
                  f"{_num(row.recent_pace):>7} {_num(row.projected):>5}{trend}{flag}")
    if current.problems:
        print(f"\nthe zone directory has {current.problems} problem(s): `featctl run ops_board check`")
    return 0


def cmd_zones(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board zones")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--desk")
    args = parser.parse_args(argv)
    directory = directory_module.load()
    zones = [z for z in directory.zones.values() if args.desk is None or z.desk == args.desk]
    if args.json:
        print(json.dumps({"desks": [d.as_dict() for d in directory.desks.values()],
                          "zones": [z.as_dict() for z in sorted(zones, key=lambda z: z.id)]}, sort_keys=True))
        return 0
    for z in sorted(zones, key=lambda z: (z.desk, z.id)):
        extra = f"  [{z.status}]" if z.status != "active" else ""
        print(f"{z.id:16} {z.name:18} {z.desk:10} crew {z.couriers:2}  opened "
              f"{z.opened.isoformat() if z.opened else '?'}{extra}")
    return 0


def cmd_zone(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board zone")
    parser.add_argument("zone")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    cfg = config.load()
    service = api.BoardService(cfg, board_module.config(), directory_module.load(), client=_client(cfg))
    try:
        found = service.zone(args.zone)
    except api.HttpError as exc:
        print(f"ops_board: {exc.message}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(found, sort_keys=True))
        return 0
    row, entry = found["row"], found["directory"]
    print(f"{row['zone']} {row['name']}".strip() + ("" if row["listed"] else "  (not in the directory)"))
    print(f"  orders today {row['orders']}  level {row['level']} (watch {row['watch_at']}, busy {row['busy_at']})")
    print(f"  per hour: day {_num(row['day_pace'])}, recent {_num(row['recent_pace'])}  projected "
          f"{_num(row['projected'])}")
    if entry:
        print(f"  desk {entry['desk']}  area {entry['area']}  status {entry['status']}  crew {entry['couriers']}")
        if entry["note"]:
            print(f"  note: {entry['note']}")
    for n in found["neighbours"]:
        print(f"  neighbour {n['zone']:16} {n['orders']:4} {n['level']}")
    if found["today"]:
        print("  today: " + ", ".join(f"{s['at'][11:16]}Z {s['orders']}" for s in found["today"]))
    return 0


def cmd_desks(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board desks")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    cfg = config.load()
    directory = directory_module.load()
    current = board_module.read(cfg, directory=directory, client=_client(cfg))
    totals = {t.key: t for t in current.desks}
    out = [{**d.as_dict(), "totals": totals[d.id].as_dict() if d.id in totals else None}
           for d in directory.desks.values()]
    if args.json:
        print(json.dumps({"at": clock.iso(current.at), "desks": out}, sort_keys=True))
        return 0
    for d in out:
        t = d["totals"] or {}
        print(f"{d['id']:10} {d['name']:16} {d['channel']:20} zones {t.get('zones', 0):2}  orders "
              f"{t.get('orders', 0):4}  busy {t.get('busy', 0)}  watch {t.get('watch', 0)}")
    return 0


def cmd_check(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board check")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--file", type=Path, default=directory_module.ZONES, help="a directory file to check")
    args = parser.parse_args(argv)
    from featurely import registry
    cfg = config.load()
    found = directory_module.problems(directory_module.load(args.file), registry.load(cfg.repo),
                                      today=clock.now().date())
    if args.json:
        print(json.dumps({"problems": [p.as_dict() for p in found]}, sort_keys=True))
    else:
        for problem in found:
            print(f"FAIL {problem}")
        print(f"zone directory: {len(found)} problem(s)")
    return 1 if found else 0


def cmd_page(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board page")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--desk")
    args = parser.parse_args(argv)
    cfg = config.load()
    conf = board_module.config()
    directory = directory_module.load()
    current = board_module.read(cfg, conf, directory=directory, client=_client(cfg))
    text = page.render_board(current, directory, refresh=None, desk=args.desk)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"ops_board: page -> {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_snapshot(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board snapshot")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    cfg = config.load()
    service = api.BoardService(cfg, board_module.config(), directory_module.load(), client=_client(cfg))
    written = api.Recorder(service, service.conf.snapshot_every).once()
    if args.json:
        print(json.dumps({"written": written is not None,
                          "snapshot": written.as_dict() if written else None}, sort_keys=True))
    elif written is None:
        print("ops_board: the history already has a snapshot at this instant; nothing written")
    else:
        print(f"ops_board: snapshot at {clock.iso(written.at)} ({len(written.zones)} zones) -> "
              f"{history.path_for(cfg, written.at.date())}")
    return 0


def cmd_history(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run ops_board history")
    parser.add_argument("--day", help="a UTC day, YYYY-MM-DD (default: today)")
    parser.add_argument("--zone")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    cfg = config.load()
    service = api.BoardService(cfg, board_module.config(), directory_module.load())
    query = {k: v for k, v in (("day", args.day), ("zone", args.zone)) if v}
    try:
        found = service._history(query)
    except api.HttpError as exc:
        print(f"ops_board: {exc.message}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(found, sort_keys=True))
        return 0
    if args.zone:
        for point in found["series"]:
            print(f"{point['at']}  {point['orders']}")
    else:
        for snap in found["snapshots"]:
            print(f"{snap['at']}  {len(snap['zones'])} zones, {sum(snap['zones'].values())} orders")
    if found["unreadable_lines"]:
        print(f"({found['unreadable_lines']} unreadable line(s) skipped)")
    if not found.get("series") and not found.get("snapshots"):
        print(f"no snapshots for {found['day']}")
    return 0


def cmd_serve(argv: list[str]) -> int:
    conf = board_module.config()
    parser = argparse.ArgumentParser(prog="featctl run ops_board serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=conf.port)
    parser.add_argument("--snapshot-every", default=None, help=f"default {conf.snapshot_every}")
    parser.add_argument("--no-snapshots", action="store_true")
    args = parser.parse_args(argv)
    every = None if args.no_snapshots else (clock.duration(args.snapshot_every) if args.snapshot_every
                                            else conf.snapshot_every)
    cfg = config.load()
    service = api.BoardService(cfg, conf, directory_module.load(), client=_client(cfg))
    return api.serve(service, args.host, args.port, snapshot_every=every)


HANDLERS = {"board": cmd_board, "zones": cmd_zones, "zone": cmd_zone, "desks": cmd_desks, "check": cmd_check,
            "page": cmd_page, "snapshot": cmd_snapshot, "history": cmd_history, "serve": cmd_serve}


def main(argv: list[str]) -> int:
    try:
        if argv and argv[0] in HANDLERS:
            return HANDLERS[argv[0]](argv[1:])
        return legacy(argv)
    except FeaturelyError as exc:
        print(f"ops_board: {exc}", file=sys.stderr)
        return exc.exit_code
