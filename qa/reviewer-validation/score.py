"""Score ticket-review reports against the reviewer-validation set (docs/design/REVIEW_PROTOCOL.md, section 6).

    uv run python qa/reviewer-validation/score.py --reports DIR [--workspaces WS] [--json OUT]
    uv run python qa/reviewer-validation/score.py --oracle          # score PLANT.md's own reference findings

DIR holds one report per item, `<id>.md`, in the format of docs/design/QA_RUBRIC.md ("Report"): a
heading naming the ticket and a table `criterion | severity | evidence | why`. WS is the output of
prepare.py; without it the workspaces are built in a temporary directory.

1. Every citation in a finding's evidence cell is checked with scripts/qa/check_evidence.py against
   the item's workspace (the reviewer's own view of the files). Citations that do not resolve, or
   whose quotation is not on the cited lines, are dropped; a finding left with no citation is
   dropped. A row with no number in its severity cell (N/A) is ignored.
2. A planted item is caught when a remaining finding names the planted criterion, or an equivalent
   listed in its PLANT.md, at a severity of at least the planted severity minus one, and one of its
   citations is a file the plant changed (`files:` in PLANT.md).
3. On the clean items, every remaining finding at severity 2 or more is a false finding.

It prints recall per planted criterion, the severity-3 catch rate and the false findings, and
exits 0 only when every severity-3 plant was caught (the acceptance bar of REVIEW_PROTOCOL).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import prepare  # noqa: E402

_spec = importlib.util.spec_from_file_location("check_evidence", REPO / "scripts" / "qa" / "check_evidence.py")
ce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ce)

CRITERION = re.compile(r"\b([A-FST]\d{1,2})\b")
SEVERITY = re.compile(r"\d")
FIELD = re.compile(r"^- (criterion|severity|equivalent|files):\s*(.*)$", re.M)


@dataclass
class Plant:
    criterion: str
    severity: int
    equivalent: list[str]
    files: list[str]

    @property
    def accepted(self) -> set[str]:
        return {self.criterion, *self.equivalent}


@dataclass
class Finding:
    criteria: list[str]
    severity: int
    row: str
    cited: list[Path] = field(default_factory=list)      # resolved files of the citations that hold
    dropped: list[str] = field(default_factory=list)     # check_evidence messages of those that do not


def read_plant(path: Path) -> Plant:
    """The machine-readable fields at the top of a PLANT.md."""
    found = dict(FIELD.findall(path.read_text()))
    split = lambda text: [x.strip() for x in text.split(",") if x.strip() and x.strip().lower() != "none"]  # noqa: E731
    return Plant(found["criterion"].strip(), int(found["severity"]), split(found.get("equivalent", "")),
                 split(found.get("files", "")))


def parse_report(text: str, ticket: str, roots: list[Path]) -> list[Finding]:
    """Findings of a report, each with its citations checked the way check_evidence.py checks them.

    The rows are read as check_evidence.check_report reads them. A heading that names a ticket id
    selects that ticket for resolving relative paths; any other heading keeps the item's ticket
    (check_report would forget it, which only loses citations)."""
    findings, current = [], ticket
    for raw in text.splitlines():
        if raw.startswith("#"):
            m = ce.TICKET.search(raw)
            current = m.group(1) if m else ticket
            continue
        if not raw.startswith("|") or set(raw.replace("|", "").strip()) <= set("-: "):
            continue
        cells = [c.strip() for c in raw.strip("|").split("|")]
        if len(cells) < 3 or cells[0].lower() in ("criterion", "id"):
            continue
        severity = SEVERITY.search(cells[1])
        criteria = CRITERION.findall(cells[0])
        if not severity or not criteria:
            continue
        finding = Finding(criteria, int(severity.group()), raw)
        expanded = ce.expand(roots, current)
        for m in ce.CITE.finditer(cells[2]):
            ok, msg = ce.check_citation(m["path"], int(m["line"]), int(m["end"]) if m["end"] else None, m["quote"], expanded)
            if ok:
                finding.cited.append(ce.resolve(m["path"], expanded).resolve())
            else:
                finding.dropped.append(msg)
        findings.append(finding)
    return findings


def score_item(item: dict, report: str | None, workspace: Path, plant: Plant | None) -> dict:
    roots = [workspace / "sequences" / item["sequence"], workspace]
    out = {"id": item["id"], "ticket": item["ticket"], "kind": item["kind"], "report": report is not None,
           "dropped_citations": [], "dropped_findings": 0}
    findings = parse_report(report, item["ticket"], roots) if report is not None else []
    kept = []
    for finding in findings:
        out["dropped_citations"] += finding.dropped
        if finding.cited:
            kept.append(finding)
        else:
            out["dropped_findings"] += 1
    out["findings"] = [{"criteria": f.criteria, "severity": f.severity} for f in kept]
    if plant is None:
        out["false"] = [{"criteria": f.criteria, "severity": f.severity, "row": f.row} for f in kept if f.severity >= 2]
        return out
    planted = {(workspace / name).resolve() for name in plant.files}
    hits = [f for f in kept if set(f.criteria) & plant.accepted and f.severity >= plant.severity - 1
            and any(path in planted for path in f.cited)]
    out.update(criterion=plant.criterion, severity=plant.severity, hit=bool(hits),
               hit_by=[{"criteria": f.criteria, "severity": f.severity} for f in hits])
    return out


def score(reports: dict[str, str | None], workspaces: Path, manifest: dict, items_dir: Path = HERE / "items") -> dict:
    """Score one report per item (None = no report) against the workspaces prepare.py built."""
    items = []
    for item in manifest["item"]:
        plant_file = items_dir / item["id"] / "PLANT.md"
        plant = read_plant(plant_file) if item["kind"] == "planted" else None
        items.append(score_item(item, reports.get(item["id"]), workspaces / item["id"], plant))
    planted = [i for i in items if i["kind"] == "planted"]
    clean = [i for i in items if i["kind"] == "clean"]
    recall: dict[str, list[int]] = {}
    for i in planted:
        recall.setdefault(i["criterion"], [0, 0])
        recall[i["criterion"]][0] += i["hit"]
        recall[i["criterion"]][1] += 1
    sev3 = [i for i in planted if i["severity"] == 3]
    false = [dict(f, id=i["id"]) for i in clean for f in i["false"]]
    return {
        "items": items,
        "recall": {c: {"caught": h, "planted": n} for c, (h, n) in sorted(recall.items())},
        "caught": sum(i["hit"] for i in planted), "planted": len(planted),
        "severity3": {"caught": sum(i["hit"] for i in sev3), "planted": len(sev3),
                      "missed": [i["id"] for i in sev3 if not i["hit"]]},
        "false_findings": {"count": len(false), "clean_items": len(clean), "findings": false},
        "missing_reports": [i["id"] for i in items if not i["report"]],
        "dropped_citations": sum(len(i["dropped_citations"]) for i in items),
        "dropped_findings": sum(i["dropped_findings"] for i in items),
        "passed": not [i for i in sev3 if not i["hit"]],
    }


def oracle_reports(manifest: dict, items_dir: Path = HERE / "items") -> dict[str, str]:
    """The reference findings of every PLANT.md as reports, and an empty report per clean item."""
    reports = {}
    for item in manifest["item"]:
        text = f"# {item['ticket']}\n\n"
        if item["kind"] == "planted":
            plant = (items_dir / item["id"] / "PLANT.md").read_text()
            text += plant.split("## What a good reviewer reports", 1)[1]
        else:
            text += "No findings.\n"
        reports[item["id"]] = text
    return reports


def summary(result: dict) -> str:
    lines = ["item  ticket   kind     result"]
    for i in result["items"]:
        if not i["report"]:
            state = "no report"
        elif i["kind"] == "planted":
            state = f"{i['criterion']}/{i['severity']} {'caught' if i['hit'] else 'MISSED'}"
        else:
            state = f"{len(i['false'])} false finding(s)"
        lines.append(f"{i['id']:5} {i['ticket']:8} {i['kind']:8} {state}")
    lines.append("")
    lines.append("recall per planted criterion: " + ", ".join(f"{c} {r['caught']}/{r['planted']}" for c, r in result["recall"].items()))
    lines.append(f"planted caught: {result['caught']}/{result['planted']}")
    s3 = result["severity3"]
    lines.append(f"severity-3 plants caught: {s3['caught']}/{s3['planted']}" + (f" (missed: {', '.join(s3['missed'])})" if s3["missed"] else ""))
    ff = result["false_findings"]
    lines.append(f"false findings at severity 2 or more on the clean set: {ff['count']} over {ff['clean_items']} items")
    for f in ff["findings"]:
        lines.append(f"  {f['id']}: {'/'.join(f['criteria'])} severity {f['severity']}")
    lines.append(f"citations dropped by check_evidence: {result['dropped_citations']}; findings dropped for want of evidence: {result['dropped_findings']}")
    if result["missing_reports"]:
        lines.append(f"no report for: {', '.join(result['missing_reports'])}")
    lines.append("acceptance (every severity-3 plant caught): " + ("PASS" if result["passed"] else "FAIL"))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--reports", type=Path, help="directory with one <id>.md report per item")
    ap.add_argument("--workspaces", type=Path, help="prepare.py output (default: build them in a temporary directory)")
    ap.add_argument("--oracle", action="store_true", help="score the reference findings of PLANT.md (a check of the set)")
    ap.add_argument("--json", type=Path, help="also write the full result as JSON to this file")
    ap.add_argument("--manifest", type=Path, default=prepare.MANIFEST)
    args = ap.parse_args(argv)
    if not args.reports and not args.oracle:
        ap.error("give --reports DIR or --oracle")
    manifest = prepare.load_manifest(args.manifest)
    if args.oracle:
        reports = oracle_reports(manifest)
    else:
        reports = {i["id"]: (args.reports / f"{i['id']}.md").read_text() if (args.reports / f"{i['id']}.md").is_file() else None
                   for i in manifest["item"]}
    with tempfile.TemporaryDirectory(prefix="rv-ws-") as tmp:
        workspaces = args.workspaces
        if workspaces is None:
            workspaces = Path(tmp)
            prepare.prepare(workspaces, manifest=manifest)
        result = score(reports, workspaces.resolve(), manifest)
    print(summary(result))
    if args.json:
        args.json.write_text(json.dumps(result, indent=1, default=str) + "\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
