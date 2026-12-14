"""`dh lineage`: what a model reads and everything that reads it, down to the dashboards and the files we
send out (ADR 0014). It answers the question every change to a shared model starts with: who else has to
keep working?

    dh lineage <name>                    one level up, every level down, then exposures, exports and tests
    dh lineage <name> --up               every level up (the sources it is built from)
    dh lineage <name> --down --depth 2   two levels down
    dh lineage <name> --column status    only the readers that name the column, followed while they pass it on
    dh lineage <name> --paths            the files alone, one per line (for rg, an editor, a review list)

<name> is a model, a seed, a source (`<source>.<table>`, e.g. `tallybird.invoices`) or an exposure. The
graph is the working tree's: dh parses again when a file changed after the last manifest.

`--column` follows a column by name: a reader is a model whose SQL names the column (outside comments); a
reader's own readers are followed when they name it too. A model that renames the column ends the trail, so
read the lines it prints, and use `--down` when in doubt.
"""

from __future__ import annotations

from . import graph as g


def _row(gr: g.Graph, distance: int, uid: str, via: str | None, origin: str) -> str:
    indent = "  " * distance
    where = gr.where(uid)
    path = gr.path(uid)
    tail = f"  (via {gr.name(via)})" if via and via != origin and distance > 1 else ""
    return f"{indent}{gr.name(uid):<{max(8, 58 - len(indent))}} {where:<20} {path}{tail}"


def column_trail(gr: g.Graph, start: str, column: str) -> list[tuple[int, str, str, list[int]]]:
    """Readers of `column` from `start` down: (distance, model, read from, lines naming it)."""
    out = []
    seen = {start}
    frontier = [start]
    distance = 0
    while frontier:
        distance += 1
        nxt = []
        for here in frontier:
            for child in sorted(gr.children(here), key=gr.name):
                if child in seen or gr.kind(child) != "model":
                    continue
                lines = gr.mentions(child, column)
                if not lines:
                    continue
                seen.add(child)
                out.append((distance, child, here, lines))
                nxt.append(child)
        frontier = nxt
    return out


def exposures_reading(gr: g.Graph, models: list[str], column: str | None) -> list[tuple[str, str, list[str]]]:
    """(exposure, the model it reads, the columns it lists of that model) for the exposures on `models`."""
    out = []
    for model in models:
        for exposure in gr.exposures_of(model):
            listed = gr.meta(exposure).get("columns") or []
            cols = [str(c) for c in listed] if isinstance(listed, list) else []
            if column and cols and not any(c == column or c.endswith("." + column) for c in cols):
                continue
            out.append((exposure, model, cols))
    return sorted(out, key=lambda t: (gr.name(t[0]), gr.name(t[1])))


def run(name: str, up: bool, down: bool, depth: int | None, column: str | None, paths: bool, parse: bool = True) -> int:
    try:
        gr = g.load(parse=parse)
        uid = gr.find(name)
    except g.Missing as exc:
        print(f"dh lineage: {exc}")
        return 1
    return show(gr, uid, up, down, depth, column, paths)


def show(gr: g.Graph, uid: str, up: bool, down: bool, depth: int | None, column: str | None, paths: bool) -> int:
    if not up and not down:
        up_depth, down_depth = 1, depth
        up = down = True
    else:
        up_depth = down_depth = depth
    upstream = gr.walk(uid, down=False, depth=up_depth) if up and not column else []
    if column:
        trail = column_trail(gr, uid, column)
        downstream = [(d, u, via) for d, u, via, _ in trail]
        lines_of = {u: lines for _, u, _, lines in trail}
    else:
        downstream = gr.walk(uid, down=True, depth=down_depth) if down else []
        lines_of = {}
    reached = [uid] + [u for _, u, _ in downstream if gr.kind(u) == "model"]
    exposures = exposures_reading(gr, reached, column)
    exports = [e for m in reached for e in gr.exports_of(m)]
    if column:
        exports = [e for e in exports if not e.columns or column in e.columns]

    if paths:
        files = [gr.path(uid)] + [gr.path(u) for _, u, _ in upstream + downstream if gr.kind(u) == "model"]
        files += sorted({gr.path(x) for x, _, _ in exposures} | {e.spec for e in exports})
        seen = set()
        for f in files:
            if f and f not in seen:
                seen.add(f)
                print(f)
        return 0

    print(f"{gr.kind(uid)} {gr.name(uid)}  ({gr.where(uid)}; {gr.path(uid) or '-'})")
    if upstream:
        label = "reads" + (" (one level; --up for all)" if up_depth == 1 else "")
        print(f"\n{label}:")
        for distance, other, via in upstream:
            print(_row(gr, distance, other, via, uid))
    if column:
        print(f"\nread by, following column {column!r}:")
        if not downstream:
            print("  (no model below it names the column; `--down` lists every reader)")
        for distance, other, via in downstream:
            print(_row(gr, distance, other, via, uid))
            print(f"{'  ' * (distance + 1)}{gr.path(other)}:{','.join(str(n) for n in lines_of[other][:8])}")
    elif down:
        models = [u for _, u, _ in downstream if gr.kind(u) == "model"]
        print(f"\nread by ({len(models)} model(s)" + ("" if down_depth is None else f", {down_depth} level(s)") + "):")
        if not downstream:
            print("  (nothing)")
        for distance, other, via in downstream:
            if gr.kind(other) != "exposure":
                print(_row(gr, distance, other, via, uid))
    if exposures:
        print("\nexposures:")
        for exposure, model, cols in exposures:
            node = gr.nodes.get(exposure) or {}
            owner = ((node.get("owner") or {}).get("email") or (node.get("owner") or {}).get("name") or "")
            shown = [c for c in cols if not column or c == column or c.endswith("." + column)]
            print(f"  {gr.name(exposure):<40} {node.get('type', ''):<12} reads {gr.name(model)}"
                  + (f" [{', '.join(shown[:6])}{', ...' if len(shown) > 6 else ''}]" if shown else "")
                  + (f"  {owner}" if owner else ""))
    if exports:
        print("\nexports (files we send out; their columns are contracts, ADR 0013):")
        for e in sorted(set(exports), key=lambda e: (e.label, e.model)):
            print(f"  {e.label:<40} reads {e.model:<44} {e.spec}")
    tested = [m for m in reached if gr.kind(m) == "model"]
    data = sum(len(gr.tests_of(m)) for m in tested)
    unit = sum(len(gr.unit_tests_of(m)) for m in tested)
    print(f"\ntests on these {len(tested)} model(s): {data} data test(s), {unit} unit test(s)"
          f"  (bin/dh test --model {gr.name(uid)} --children)")
    return 0
