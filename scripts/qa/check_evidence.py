"""Check that the evidence quoted in a review report exists.

A review (docs/design/REVIEW_PROTOCOL.md) cites evidence as `path:line` followed by a quotation in
double quotes, e.g. `tickets/LL-03/ticket.md:12 "amounts are integers"`. LLM reviewers sometimes
cite lines that do not say what they quote. This script resolves every citation against the
repository and reports, per finding row, whether each quotation appears on the cited line (or
within two lines of it, to allow for wrapped text).

    uv run python scripts/qa/check_evidence.py REPORT.md --root sequences/ledgerline

Paths are resolved against the current ticket's directory (the nearest heading naming a ticket id
such as `LL-03` selects `<root>/tickets/LL-03`), then each --root and its `environment/repo`, then
the repository root. Exit status is 1 if any
citation does not match, so a pipeline can drop or flag those findings.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CITE = re.compile(r"`?(?P<path>[\w./@+-]+\.[\w]+):(?P<line>\d+)(?:-(?P<end>\d+))?`?\s*(?:,\s*)?(?P<quote>[\"“][^\"”]+[\"”])?")
SLACK = 2
TICKET = re.compile(r"\b([A-Z]{2,4}-\d{2})\b")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("`", "")).strip().lower()


def resolve(path: str, roots: list[Path]) -> Path | None:
    for root in roots:
        candidate = (root / path).resolve()
        if candidate.is_file():
            return candidate
    # Reviewers abbreviate paths ("test_mf03.py", "design/x/tickets/MF-02.md"): accept a unique
    # file under the given roots whose path ends with the cited one.
    for root in roots[:-1]:
        if root.is_dir():
            hits = {h.resolve() for h in root.rglob(Path(path).name) if h.is_file() and str(h).endswith(path) and " 2" not in h.name}
            if len(hits) == 1:
                return hits.pop()
    return None


def check_citation(path: str, line: int, end: int | None, quote: str | None, roots: list[Path]) -> tuple[bool, str]:
    target = resolve(path, roots)
    if target is None:
        return False, f"{path}: file not found"
    lines = target.read_text(errors="replace").splitlines()
    last = end or line
    if line < 1 or line > len(lines):
        return False, f"{path}:{line}: line out of range (file has {len(lines)} lines)"
    if not quote:
        return True, f"{path}:{line}: exists (no quotation to match)"
    window = " ".join(lines[max(0, line - 1 - SLACK): min(len(lines), last + SLACK)])
    wanted = norm(quote.strip("\"“”"))
    # A long quotation may be abridged with an ellipsis: every piece must appear in order.
    pieces = [p.strip() for p in re.split(r"\.\.\.|…", wanted) if p.strip()]
    hay, pos = norm(window), 0
    for piece in pieces:
        found = hay.find(piece, pos)
        if found < 0:
            return False, f"{path}:{line}: quotation not found near the cited line: {quote}"
        pos = found + len(piece)
    return True, f"{path}:{line}: ok"


def expand(roots: list[Path], ticket: str | None) -> list[Path]:
    out = []
    for root in roots:
        if ticket:
            out.append(root / "tickets" / ticket)
            out.append(root / ticket)
        out += [root, root / "environment" / "repo"]
    return out + [REPO]


def check_report(report: Path, roots: list[Path]) -> list[tuple[str, bool, str]]:
    results, ticket = [], None
    for raw in report.read_text().splitlines():
        if raw.startswith("#"):
            m = TICKET.search(raw)
            ticket = m.group(1) if m else None
            continue
        if not raw.startswith("|") or set(raw.replace("|", "").strip()) <= set("-: "):
            continue
        cells = [c.strip() for c in raw.strip("|").split("|")]
        if len(cells) < 3 or cells[0].lower() in ("criterion", "id"):
            continue
        for m in CITE.finditer(cells[2]):
            ok, msg = check_citation(m["path"], int(m["line"]), int(m["end"]) if m["end"] else None, m["quote"], expand(roots, ticket))
            results.append((cells[0], ok, msg))
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("report", type=Path)
    ap.add_argument("--root", type=Path, action="append", default=[], help="directory to resolve paths against (repeatable)")
    args = ap.parse_args(argv)
    roots = [r.resolve() for r in args.root]
    results = check_report(args.report, roots)
    bad = [r for r in results if not r[1]]
    for criterion, ok, msg in results:
        print(f"{'ok  ' if ok else 'FAIL'} {criterion}: {msg}")
    print(f"{len(results)} citations, {len(bad)} not matching")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
