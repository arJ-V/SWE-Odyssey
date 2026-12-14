"""Build the reviewer workspaces of the reviewer-validation set (docs/design/REVIEW_PROTOCOL.md, section 6).

    uv run python qa/reviewer-validation/prepare.py --out /tmp/rv            # every item
    uv run python qa/reviewer-validation/prepare.py --out /tmp/rv rv03 rv11  # some items

Each item becomes `<out>/<id>/`, a self-contained directory laid out like this repository, with only
what a ticket reviewer reads:

    REVIEW.md                                  the brief (same wording for every item)
    docs/PRINCIPLES.md, docs/design/*.md       the rubric and the documents it points to
    docs/design/<seq>/                         the sequence design
    archive/pilot/atlas-commerce/AUTHORING.md  the grader contract
    scripts/atlas/grader_lib/                  the helpers the graders import
    sequences/<seq>/                           README, sequence.toml, testing/, environment/ and tickets/
      environment/repo/                        the item's START STATE: the base plus the gold patches of
                                               every earlier ticket, already applied
      tickets/<ID>/                            the item's ticket (planted or clean)
      tickets/<other>/                         the other tickets, as committed

The sequence material comes from the commit named in manifest.toml (`source_commit`), so later edits
to `sequences/` do not change the set; the rubric files come from the working tree, so a rubric
change is tested as it stands. An item's `workspace.patch`, if any, is applied last. Nothing from
`PLANT.md` or from the manifest's planted flags reaches the workspace, and no `.git` is left behind.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MANIFEST = HERE / "manifest.toml"

# Read by a reviewer: the rubric and what it points to (taken from the working tree).
RUBRIC_FILES = [
    "docs/PRINCIPLES.md",
    "docs/design/QA_RUBRIC.md",
    "docs/design/REVIEW_PROTOCOL.md",
    "docs/design/DESIGN_RUBRIC.md",
    "docs/design/PORTFOLIO.md",
    "docs/design/BUILD.md",
]
# Taken from the pinned commit, besides the sequence itself and its design.
PINNED_FILES = ["archive/pilot/atlas-commerce/AUTHORING.md", "scripts/atlas/grader_lib"]

BRIEF = """\
# Review brief

Review ticket **{ticket}** of the chain sequence `{seq}` (position {position} of {count}) with
`docs/design/QA_RUBRIC.md`, working as `docs/design/REVIEW_PROTOCOL.md` section 2 describes
(blind first, reasons before verdicts, evidence for every finding).

Everything you need is in this directory; do not look for the sequence anywhere else.

- The ticket: `sequences/{seq}/tickets/{ticket}/` (`ticket.md`, `ticket.toml`, `tests/`, `gold.patch`,
  `known_bad/`, `hints.md`).
- The start state: `sequences/{seq}/environment/repo/` is {start}
- {later}
- The design: `docs/design/{seq}/SEQUENCE.md` and `docs/design/{seq}/tickets/{ticket}.md`, and the
  sequence's `sequences/{seq}/README.md`.
- The grader contract: `archive/pilot/atlas-commerce/AUTHORING.md` sections 3 and 6; the helpers the
  graders import are in `scripts/atlas/grader_lib/`.
- The model probes of `docs/design/REVIEW_PROTOCOL.md` section 3 and model runs have not been made
  for this review (`sequences/{seq}/testing/fact_probes/` holds the build's platform probes). For D7
  and D8 reason from the files, or mark the criterion N/A.

Write the report in the rubric's format:

- a first heading that names the ticket, `# {ticket}`;
- the table `| criterion | severity | evidence | why |`, one row per finding with severity 1 or more;
- evidence as `path:line "quoted text"`. Give paths relative to `sequences/{seq}/`
  (`tickets/{ticket}/ticket.md:12`, `environment/repo/<file>:40`) or relative to this directory
  (`docs/design/{seq}/tickets/{ticket}.md:8`). Code that exists only after a reference change is
  cited by its line in that ticket's `gold.patch`;
- then one line with the highest severity and the verdict, and the free-text other major issue.
"""


def load_manifest(path: Path = MANIFEST) -> dict:
    return tomllib.loads(path.read_text())


def ticket_order(sequence_dir: Path) -> list[str]:
    return [t["id"] for t in tomllib.loads((sequence_dir / "sequence.toml").read_text())["tickets"]]


def _run(command: list[str], cwd: Path, stdin: bytes | None = None) -> None:
    done = subprocess.run(command, cwd=cwd, input=stdin, capture_output=True)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command)} (in {cwd}) failed:\n{done.stderr.decode(errors='replace')}")


def _apply(patch: Path, directory: Path) -> None:
    """`git apply` a patch to a plain directory (a throw-away repository makes paths unambiguous)."""
    _run(["git", "init", "-q"], directory)
    try:
        _run(["git", "apply", "--whitespace=nowarn", str(patch)], directory)
    finally:
        shutil.rmtree(directory / ".git", ignore_errors=True)


def _ignore(directory, names):
    return [n for n in names if n == "__pycache__" or " 2" in n or n.endswith(".pyc") or n == ".DS_Store"]


def prepare_item(item: dict, out: Path, commit: str) -> Path:
    """Build one item's workspace under `out` and return its path."""
    seq, ticket, item_dir = item["sequence"], item["ticket"], HERE / "items" / item["id"]
    ws = out / item["id"]
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    paths = [f"sequences/{seq}", f"docs/design/{seq}", *PINNED_FILES]
    archive = subprocess.run(["git", "archive", "--format=tar", commit, *paths], cwd=REPO, capture_output=True)
    if archive.returncode != 0:
        raise RuntimeError(f"git archive {commit} failed: {archive.stderr.decode(errors='replace')}")
    _run(["tar", "-x", "-f", "-"], ws, stdin=archive.stdout)
    for name in RUBRIC_FILES:
        target = ws / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, target)

    sequence = ws / "sequences" / seq
    order = ticket_order(sequence)
    position = order.index(ticket)
    repo = sequence / "environment" / "repo"
    for earlier in order[:position]:
        _apply(sequence / "tickets" / earlier / "gold.patch", repo)

    shutil.rmtree(sequence / "tickets" / ticket)
    shutil.copytree(item_dir / "ticket", sequence / "tickets" / ticket, ignore=_ignore)
    if (item_dir / "workspace.patch").is_file():
        _apply(item_dir / "workspace.patch", ws)

    earlier, later = order[:position], order[position + 1:]
    if earlier:
        start = (f"the base repository with the reference changes of {', '.join(earlier)} already\n"
                 f"  applied. Their `gold.patch` files are in `sequences/{seq}/tickets/`; read them to see what each\n"
                 f"  earlier ticket added, but do not apply them again.")
    else:
        start = "the base repository: this is the first ticket, so no reference change is applied."
    later_line = (f"The later tickets ({', '.join(later)}) are in `sequences/{seq}/tickets/` too."
                  if later else "This is the last ticket of the sequence.")
    (ws / "REVIEW.md").write_text(BRIEF.format(
        ticket=ticket, seq=seq, position=position + 1, count=len(order), start=start, later=later_line))
    for leftover in ws.rglob(".git"):
        shutil.rmtree(leftover, ignore_errors=True)
    return ws


def check_item(item: dict, ws: Path) -> list[str]:
    """Problems with a built workspace: a gold or known-bad patch that does not apply to the start
    state, or a leftover that would tell a reviewer the item is planted."""
    problems = []
    repo = ws / "sequences" / item["sequence"] / "environment" / "repo"
    ticket = ws / "sequences" / item["sequence"] / "tickets" / item["ticket"]
    _run(["git", "init", "-q"], repo)
    try:
        for patch in [ticket / "gold.patch", *sorted((ticket / "known_bad").glob("*.patch"))]:
            done = subprocess.run(["git", "apply", "--check", "--whitespace=nowarn", str(patch)], cwd=repo, capture_output=True)
            if done.returncode != 0:
                problems.append(f"{patch.relative_to(ws)} does not apply: {done.stderr.decode(errors='replace').strip()[:200]}")
    finally:
        shutil.rmtree(repo / ".git", ignore_errors=True)
    for name in ("PLANT.md", "workspace.patch", "manifest.toml"):
        problems += [f"{p.relative_to(ws)} is in the workspace" for p in ws.rglob(name)]
    return problems


def prepare(out: Path, ids: list[str] | None = None, manifest: dict | None = None) -> dict[str, Path]:
    manifest = manifest or load_manifest()
    commit = manifest["set"]["source_commit"]
    items = [i for i in manifest["item"] if not ids or i["id"] in ids]
    missing = sorted(set(ids or []) - {i["id"] for i in items})
    if missing:
        raise SystemExit(f"not in the manifest: {', '.join(missing)}")
    out.mkdir(parents=True, exist_ok=True)
    return {item["id"]: prepare_item(item, out, commit) for item in items}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True, help="directory to write the workspaces into")
    ap.add_argument("--check", action="store_true",
                    help="also check that every gold and known-bad patch applies to its item's start state")
    ap.add_argument("ids", nargs="*", help="item ids (default: every item)")
    args = ap.parse_args(argv)
    manifest = load_manifest()
    built = prepare(args.out.resolve(), args.ids, manifest)
    failed = 0
    for item in manifest["item"]:
        if item["id"] not in built:
            continue
        problems = check_item(item, built[item["id"]]) if args.check else []
        failed += bool(problems)
        print(f"{item['id']}: {built[item['id']]}" + ("".join(f"\n  {p}" for p in problems)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
