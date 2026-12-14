"""The board page: one HTML document, rendered on the server, for the wall screens on the dispatch floor
and anyone's browser (ADR 0015).

No script, no external stylesheet, no font: the floor's screens are kiosks behind the office proxy,
and a page that needs nothing but itself keeps working when the proxy does not. It reloads itself
every `page.refresh_seconds` (board.yaml). Every value from the directory is escaped: zone names and
notes are typed by people.

    render_board(board, directory, refresh=30, desk=None)   -> str
    render_zone(row, zone, desk, snapshots, neighbours)     -> str
    render_error(status, message)                           -> str
"""

from __future__ import annotations

import datetime as dt
import html

from featurely import clock

REF = "zone_orders_today@1"

STYLE = """
body { font-family: system-ui, sans-serif; margin: 1.5rem; background: #fafafa; color: #1d1d1d; }
h1 { font-size: 1.6rem; margin: 0 0 .25rem; }
h2 { font-size: 1.2rem; margin: 1.5rem 0 .5rem; }
p.meta { color: #555; margin: 0 0 1rem; }
nav a { margin-right: .75rem; }
table { border-collapse: collapse; min-width: 40rem; background: #fff; }
th, td { padding: .35rem .7rem; border-bottom: 1px solid #ddd; text-align: left; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
tr.busy td { background: #fde2e1; font-weight: 600; }
tr.watch td { background: #fff4d6; }
tr.unlisted td { font-style: italic; }
tr.total td { font-weight: 600; border-top: 2px solid #999; }
.banner { background: #fff4d6; border: 1px solid #e0b000; padding: .5rem .75rem; margin: 0 0 1rem; }
.tag { font-size: .8rem; padding: 0 .35rem; border: 1px solid #999; border-radius: .2rem; margin-left: .35rem; }
.bar { display: inline-block; height: .8rem; background: #6a8fd8; vertical-align: middle; }
"""


def _e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _num(value) -> str:
    if value is None:
        return "&ndash;"
    if isinstance(value, float):
        return f"{value:.1f}"
    return _e(value)


def _document(title: str, body: str, refresh: int | None = None) -> str:
    head = ['<!doctype html>', '<html lang="en">', "<head>", '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">']
    if refresh:
        head.append(f'<meta http-equiv="refresh" content="{int(refresh)}">')
    head += [f"<title>{_e(title)}</title>", f"<style>{STYLE}</style>", "</head>"]
    return "\n".join(head + ["<body>", body, "</body>", "</html>"]) + "\n"


def _tags(row) -> str:
    tags = []
    if row.status == "unlisted":
        tags.append("not in the directory")
    elif row.status in ("paused", "retired"):
        tags.append(row.status)
    if row.trend in ("rising", "easing"):
        tags.append(row.trend)
    return "".join(f'<span class="tag">{_e(t)}</span>' for t in tags)


def _zone_rows(rows) -> list[str]:
    out = []
    for row in rows:
        classes = " ".join(c for c in (row.level if row.level != "normal" else "",
                                       "unlisted" if not row.listed else "") if c)
        out.append(
            f'<tr class="{_e(classes)}"><td><a href="/zones/{_e(row.zone)}">{_e(row.zone)}</a>{_tags(row)}</td>'
            f"<td>{_e(row.name)}</td><td class=\"n\">{_num(row.orders)}</td><td>{_e(row.level)}</td>"
            f'<td class="n">{_num(row.busy_at)}</td><td class="n">{_num(row.day_pace)}</td>'
            f'<td class="n">{_num(row.recent_pace)}</td><td class="n">{_num(row.projected)}</td>'
            f'<td class="n">{_num(row.couriers)}</td></tr>')
    return out


HEADER = ('<tr><th>Zone</th><th>Name</th><th class="n">Orders today</th><th>Level</th><th class="n">Busy at</th>'
          '<th class="n">Per hour (day)</th><th class="n">Per hour (recent)</th><th class="n">Projected</th>'
          '<th class="n">Couriers</th></tr>')


def render_board(board, directory, *, refresh: int | None = 30, desk: str | None = None) -> str:
    """The board page: a section per desk (the zones the directory does not list last), with the
    desk's total; `desk` shows one desk only."""
    parts = [f"<h1>{_e(board.title)}</h1>",
             f'<p class="meta">At {_e(clock.iso(board.at))} ({_e(REF)}); about '
             f"{round(board.share * 100)}% of a day's orders are expected by now. "
             f"Reloads every {_e(refresh)} s.</p>" if refresh else
             f'<p class="meta">At {_e(clock.iso(board.at))} ({_e(REF)}).</p>']
    links = ['<a href="/">all desks</a>'] + [f'<a href="/?desk={_e(d.id)}">{_e(d.name or d.id)}</a>'
                                            for d in directory.desks.values()]
    parts.append("<nav>" + "".join(links) + "</nav>")
    if board.problems:
        parts.append(f'<p class="banner">The zone directory has {board.problems} problem(s): '
                     f'<a href="/v1/directory/problems">see them</a>; the board still shows every zone.</p>')
    desks = [d for d in directory.desks.values() if desk is None or d.id == desk]
    totals = {t.key: t for t in board.desks}
    for d in desks:
        rows = [r for r in board.rows if r.desk == d.id]
        if not rows:
            continue
        total = totals.get(d.id)
        channel = f" &middot; {_e(d.channel)}" if d.channel else ""
        parts.append(f"<h2>{_e(d.name or d.id)}{channel}</h2>")
        parts.append("<table>" + HEADER + "".join(_zone_rows(rows)))
        if total is not None:
            parts.append(f'<tr class="total"><td>Total</td><td>{total.zones} zones, {total.busy} busy, '
                         f'{total.watch} watch</td><td class="n">{_num(total.orders)}</td><td></td><td></td>'
                         f'<td></td><td></td><td class="n">{_num(total.projected)}</td>'
                         f'<td class="n">{_num(total.couriers)}</td></tr>')
        parts.append("</table>")
    unlisted = [r for r in board.rows if not r.listed]
    if unlisted and desk is None:
        parts.append("<h2>Not in the zone directory</h2>")
        parts.append("<p>These zones have orders today and no entry in the directory: add them "
                     "(docs/runbooks/ops-board.md).</p>")
        parts.append("<table>" + HEADER + "".join(_zone_rows(unlisted)) + "</table>")
    if not board.rows:
        parts.append("<p>No zone to show: the directory runs none today and no zone has counters.</p>")
    return _document(board.title, "\n".join(parts), refresh)


def _curve(series: list[tuple[dt.datetime, int]], width: int = 240) -> str:
    """The zone's day so far as a list of bars, one per snapshot (no script, no image)."""
    if not series:
        return "<p>No snapshots yet today.</p>"
    top = max(1, max(n for _, n in series))
    lines = ['<table><tr><th>At</th><th class="n">Orders today</th><th></th></tr>']
    for at, n in series:
        bar = max(0, round(width * n / top))
        lines.append(f'<tr><td>{_e(clock.iso(at)[11:16])}Z</td><td class="n">{_num(n)}</td>'
                     f'<td><span class="bar" style="width:{bar}px"></span></td></tr>')
    lines.append("</table>")
    return "".join(lines)


def render_zone(row, zone, desk, series, neighbours, *, refresh: int | None = 30) -> str:
    """One zone's page: the board's row, the directory entry, its neighbours' rows and the day so far
    from the board's snapshots."""
    title = f"{row.zone} {row.name}".strip()
    parts = [f"<h1>{_e(title)}</h1>", '<nav><a href="/">the board</a></nav>']
    if not row.listed:
        parts.append('<p class="banner">This zone is not in the zone directory.</p>')
    facts = [("Orders today", _num(row.orders)), ("Level", _e(row.level)),
             ("Watch at / busy at", f"{_num(row.watch_at)} / {_num(row.busy_at)}"),
             ("Per hour since 00:00Z", _num(row.day_pace)), ("Per hour, recent", _num(row.recent_pace)),
             ("Projected today", _num(row.projected))]
    if zone is not None:
        facts += [("Desk", _e(desk.name if desk else zone.desk)), ("Area", _e(zone.area)),
                  ("Status", _e(zone.status)), ("Opened", _e(zone.opened.isoformat() if zone.opened else "")),
                  ("Evening crew", _num(zone.couriers))]
        if zone.until:
            facts.append(("Paused until", _e(zone.until.isoformat())))
        if zone.note:
            facts.append(("Note", _e(zone.note)))
    parts.append("<table>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in facts) + "</table>")
    if neighbours:
        parts.append("<h2>Neighbours</h2>")
        parts.append("<table>" + HEADER + "".join(_zone_rows(neighbours)) + "</table>")
    parts.append("<h2>Today so far</h2>")
    parts.append(_curve(series))
    return _document(title, "\n".join(parts), refresh)


def render_error(status: int, message: str) -> str:
    return _document(f"{status}", f"<h1>{status}</h1><p>{_e(message)}</p><p><a href=\"/\">the board</a></p>")
