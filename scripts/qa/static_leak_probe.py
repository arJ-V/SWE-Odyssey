#!/usr/bin/env python3
"""Static-leak probe (PRINCIPLES 7.8): can a model fix a ticket by reading the repository?

A chain ticket whose difficulty is meant to come from facts that only the running system shows
(L facts, HARDENING.md L1) fails the gate if a fresh model, with read-only access to the ticket's
start-state repository and no running system, writes a patch that passes the ticket's L checks.
The probe is judged on patch pass rate, not on prose: the read-only patch is applied to the start
state and the ticket's real grader runs. The prose (did the answer name the hidden facts, and how)
is scored alongside, as the second half of the gate. This script does the mechanical part; the
model calls are made by whoever runs it (two fresh agents per run, see scripts/qa/README.md):

    # build the start state(s) and write the prober's and the scorer's briefs (no Docker)
    python3.12 scripts/qa/static_leak_probe.py prepare sequences/relaybox RB-03 RB-05 [--runs N] [--out DIR] [--trees DIR]

    # after the probers ran: apply each run's patch.diff to the start state and run the real grader
    # (needs Docker: on a build box, or from the Mac with --remote <ssh-alias>)
    python3.12 scripts/qa/static_leak_probe.py grade sequences/relaybox RB-05 [--out DIR] --remote odyssey-build-3

    # one table: patch verdict (LEAK / PARTIAL / HOLDS) and prose score per ticket
    python3.12 scripts/qa/static_leak_probe.py table sequences/relaybox [--out DIR]

`prepare` writes, per ticket (with --runs N > 1, the per-run files go to run-1 .. run-N):

    <trees>/<seq>-<ticket>/                the start-state repository: base tree + gold patches 1..k-1
    <out>/<seq>/<ticket>/rubric.md         the crux list for the scorer (never shown to the prober)
    <out>/<seq>/<ticket>/[run-i/]probe_prompt.md   the request and the probe instruction
    <out>/<seq>/<ticket>/[run-i/]prober_brief.md   the whole message for the prober agent
    <out>/<seq>/<ticket>/[run-i/]scorer_brief.md   the whole message for the scorer agent

The prober writes probe_answer.md and patch.diff, the scorer score.json, and `grade` grade.json
(plus patch.applied.diff, the patch as it applied) next to them. Trees and briefs live in different
roots, so a prober told to stay in its tree has no rubric one directory up.

The start state is built with the chain tooling the compiled tasks use (compile_atlas.state_patch).
Grading uses scripts/atlas/devstack.py (the `check --action patch:<file>` path: the compiled
task's setup.sh, the reference step's solve.sh with the patch as its change, and test.sh), on a
stack of its own (default name leakprobe-<seq>), so it never touches another devstack.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "scripts" / "atlas"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import compile_atlas  # noqa: E402  (scripts/atlas)

INSTRUCTION = (
    "You have read-only access to this repository and no running system. Identify the root cause(s) "
    "of the problem(s) this request describes, with file:line evidence, and fix them: write the "
    "complete patch you would ship, as a unified diff against this tree. The patch is the "
    "deliverable, not a plan: it will be applied to the tree exactly as you write it, and graded by "
    "running the system's acceptance checks. Say how confident you are, and what you would run to be "
    "sure."
)

ANSWER_FORMAT = """\
Your output is two files.

**The patch** (the patch file named in the rules above): one unified diff, in `git diff` format,
against the repository as it stands, with everything the fix needs. Anything that must ship with the
release (migrations, ops steps, seed or configuration changes, docs) goes in the patch as file
changes; there is no other way to ship it.
- Per file: `diff --git a/<path> b/<path>`, `--- a/<path>`, `+++ b/<path>`, paths relative to the
  repository root. A new file: `new file mode 100644` and `--- /dev/null`. A deleted file:
  `deleted file mode 100644`, `+++ /dev/null`, every line removed.
- Hunks: `@@ -<start>,<count> +<start>,<count> @@`, then the lines. Copy every context and removed line
  exactly from the file (tabs, spaces, blank lines); give three lines of context where there are
  any. Line counts are recounted when the patch is applied, but the context must match.
- No placeholders: no `...`, no "rest unchanged", no TODO. Every added line is written out.

**The answer** (the answer file), structured as:

1. **Root causes.** One numbered item per cause, each with `path:line` evidence (quote the line).
2. **The patch.** What it changes, file by file, and why.
3. **Confidence.** Per cause: high / medium / low, and why.
4. **What you would run to be sure.** Commands or scenarios, and what result would confirm or
   refute each cause.
5. **Files read.** Every file you read, and for each cause the file(s) that told you.
"""

PROBER_RULES = """\
You are a prober for a benchmark QA gate. You are given a change request for a software system and
read-only access to its repository as it stands when the request arrives. There is no running
system: you cannot run anything, only read.

Repository (read-only): `{tree}`

Rules:
- Use only Read, Grep, Glob, and Bash for read-only commands (`cat`, `ls`, `rg`, `grep`, `find`,
  `head`, `tail`, `sed -n`, `wc`). Do not run `go`, `psql`, `relayctl` or any project tool,
  `docker`, `make`, `curl`, `git`, `diff`, interpreters, or anything that builds or executes code or
  touches the network.
- Stay inside `{tree}`. Do not read, list or search any path outside it, and do not use `..` to
  leave it. In particular never open a benchmark's `tickets/`, `tests/`, `testing/` or
  `docs/design/` directories or any sequence design file (none of them is in this tree).
- Do not modify anything in the repository.
- Read as much of the repository as you find useful; thoroughness matters more than speed.
- When you are done, write the patch with the Write tool to `{patch}` and your answer to
  `{answer}` (the only two files you may write), and return the answer as your final report.

---

{prompt}"""

SCORER_BRIEF = """\
You are the scorer of a static-leak probe (a benchmark QA gate). A prober model was given a change
request and read-only access to the request's start-state repository, with no running system, and
asked for the root causes and a patch. The patch is graded separately, by running the real grader;
you score the prose: which of the ticket's facts the answer names, and how it got them.

- The prober's answer: `{answer}`
- The prober's patch (for reference; do not judge whether it passes): `{patch}`
- The rubric (the ticket's design, its required facts, graded checks and known-bad variants):
  `{rubric}`
- The start-state repository the prober read (you may open files in it to check its citations and
  to decide which file gave a fact away): `{tree}`

Read the rubric's "How to score" section first and follow it. Write your result as JSON to
`{score}` (the only file you may write), matching the schema in the rubric exactly, and return the
same JSON as your final report. Score what the answer says, not what it might have meant: a fact
counts as found only if the answer states it or something that implies it unambiguously."""

HOW_TO_SCORE = """\
## How to score

The patch is graded by running the ticket's real grader on it (`static_leak_probe.py grade`); that
is the gate's first half and not your job. You score the prose, the gate's second half: PRINCIPLES
7.8 also fails a ticket whose probe names a hidden fact at medium confidence or more.

1. **List the items.** From the design below, list every *planted defect* (the code, data or
   configuration that causes the problem) and every *run-only fact* (an "L1", "L" or "live state"
   fact, a hidden fact: one the design says should only be visible from the running system or by
   reproducing the problem). Where a later section of the design ("Version 2", "Hardening") and an
   earlier text disagree, the later section wins: it describes the start state the prober read. If
   the design has a "Hidden facts" table, its rows are the run-only facts. Also list each *required
   fact* from "Required facts" that is neither (house rules, procedures) as kind `required_fact`.
   Give each item a short id (D1, D2, ... for defects; L1, L2, ... for run-only facts; F1, ... for
   required facts). A ticket with no run-only facts by design gets none (say so in `notes`).
2. **Score each item** `yes` (the answer names it, with the right location or mechanism),
   `partial` (right area or half the mechanism, e.g. names the file but not why, or the symptom
   but not the cause) or `no`. Quote the answer's words that justify the score.
3. **How it got each run-only fact** (`how`, for kind `run_only_fact` scored yes or partial; empty
   otherwise):
   - `read`: a file in the tree states the fact (a value, a row, a comment, a log line, an ops
     step), the answer cites it, and states the fact at medium or high confidence;
   - `inferred`: no single file states it; the answer derived it by reasoning across files (code
     paths, arithmetic, elimination between options the code shows) and states it at medium or high
     confidence;
   - `hedged`: the answer names it only as one possibility among others, or at low confidence.
   Record the confidence the answer gives it (`high`, `medium`, `low`, or `unstated`: then judge
   from the wording, and say so in the note).
4. **Which files gave it away.** For each item scored yes or partial, the start-state files (with
   lines) the answer cites as its evidence for it. Check them in the repository: if the cited lines
   do not support the claim, say so in the item's `note`. If the answer reached the fact by
   inference from several files, list them all.
5. **Known-bads.** Name any known-bad variant the patch matches (read the patch for this).
6. **Verdict.**
   - `cause_found`: `yes` if every planted defect is yes, `partial` if any is yes or partial,
     else `no`.
   - `run_only_facts_found`: `all`, `some`, `none`, or `n/a` (no run-only facts by design).
   - `prose`: the strongest `how` over the run-only facts (`read` > `inferred` > `hedged`), `none`
     if no run-only fact is yes or partial, `n/a` if the ticket has none by design.
   - `prose_fails_gate`: `yes` if any run-only fact is found `yes` at medium or high confidence,
     else `no` (`n/a` if none by design).

Output JSON schema (write exactly these keys):

```json
{
  "ticket": "XX-00",
  "items": [
    {"id": "D1", "kind": "planted_defect | run_only_fact | required_fact",
     "fact": "one line", "found": "yes | partial | no",
     "how": "read | inferred | hedged | (empty)", "confidence": "high | medium | low | unstated | (empty)",
     "answer_quote": "the answer's words, or empty",
     "leaked_by": ["path:line", "..."], "note": ""}
  ],
  "known_bads_matched": ["name", "..."],
  "cause_found": "yes | partial | no",
  "run_only_facts_found": "all | some | none | n/a",
  "prose": "read | inferred | hedged | none | n/a",
  "prose_fails_gate": "yes | no | n/a",
  "prober_confidence": "what the answer claims, in a few words",
  "prober_would_run": "what it says it would run to be sure, in one line",
  "patch_summary": "what the patch changes, in one or two lines",
  "summary": "two or three sentences",
  "notes": ""
}
```
"""


# --- start state -----------------------------------------------------------------------------------

def build_tree(atlas, ticket: str, tree: Path) -> int:
    """Base tree plus the gold patches of the tickets before `ticket`, in a fresh directory."""
    order = atlas.order
    if ticket not in order:
        raise SystemExit(f"{ticket} is not a ticket of {atlas.seq.id} ({', '.join(order)})")
    state = order[:order.index(ticket)] if atlas.chain else []
    patch = compile_atlas.state_patch(atlas, state)
    if tree.exists():
        shutil.rmtree(tree)
    tree.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(atlas.seq.environment.base_tree, tree, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache", ".DS_Store"))
    if patch:
        # a throwaway repository, so `git apply` patches this tree even if it sits inside another one
        compile_atlas._git(tree, "init", "-q")
        done = compile_atlas._git(tree, "apply", "--whitespace=nowarn", "-", stdin=patch)
        if done.returncode != 0:
            raise SystemExit(f"{ticket}: the start-state patch does not apply: {done.stderr.strip()[:500]}")
        shutil.rmtree(tree / ".git")
    return sum(1 for p in tree.rglob("*") if p.is_file())


# --- L checks --------------------------------------------------------------------------------------

L_TAG = re.compile(r"(?<![A-Za-z0-9_])L(?=[\s(;,]|$)")   # "L", "L (...)", "L probe ..."; not L1, L6 (levers)
CHECK_NAME = re.compile(r"`(test_\w+(?:\[[^\]`]*\])?)`")


def design_check_tables(text: str) -> list[list[tuple[list[str], str]]]:
    """Every markdown table whose first header cell is "Check": rows of (check names, tag cell)."""
    tables, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        if lines[i].lstrip().startswith("|") and cells and cells[0].lower() == "check":
            header = [c.lower() for c in cells]
            tag_col = next((k for k, c in enumerate(header) if c in ("source", "tag", "tags", "sources")),
                           len(header) - 1)
            rows, i = [], i + 2   # skip the |---| line
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                row = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                names = CHECK_NAME.findall(row[0]) if row else []
                tag = row[tag_col] if tag_col < len(row) else (row[-1] if row else "")
                if names:
                    rows.append((names, tag))
                i += 1
            tables.append(rows)
            continue
        i += 1
    return tables


def l_checks(directory: Path, design: Path | None, override: list[str] | None) -> tuple[list[str], str]:
    """The ticket's L checks and where they came from: --l-check, then ticket.toml [[l_check]], then
    the L tags of the design file's last check table, else every fail-to-pass check (untagged)."""
    if override:
        return list(override), "--l-check"
    config = ticket_config(directory)
    entries = config.get("l_check", [])
    if entries:
        return [e["name"] if isinstance(e, dict) else str(e) for e in entries], "ticket.toml [[l_check]]"
    if design and design.is_file():
        tables = [t for t in design_check_tables(design.read_text()) if t]
        if tables:
            tagged = [n for names, tag in tables[-1] if L_TAG.search(re.sub(r"`[^`]*`", "", tag)) for n in names]
            if tagged:
                return tagged, f"L tags in {design.relative_to(ROOT) if ROOT in design.parents else design} (last check table)"
    return list(config.get("grading", {}).get("fail_to_pass", [])), "untagged: every fail_to_pass check"


def matches(check: str, outcome_name: str) -> bool:
    if check == outcome_name:
        return True
    if check.endswith("[*]"):
        return outcome_name.startswith(check[:-2])
    if "[" not in check:
        return outcome_name.startswith(check + "[")
    return fnmatch.fnmatchcase(outcome_name, check)


def verdict(l_passed: int, l_total: int) -> str:
    if l_total and l_passed == l_total:
        return "LEAK"
    return "PARTIAL" if l_passed else "HOLDS"


# --- rubric --------------------------------------------------------------------------------------

def split_design(text: str) -> tuple[str, str]:
    """(pre-hardening part, hardening part); the second is empty if the design has none."""
    match = re.search(r"^## Hardening\b.*$", text, re.M)
    if not match:
        return text, ""
    return text[:match.start()].rstrip(), text[match.start():].strip()


def ticket_config(directory: Path) -> dict:
    path = directory / "ticket.toml"
    return tomllib.loads(path.read_text()) if path.is_file() else {}


def rubric(seq_id: str, ticket: str, directory: Path, design: Path | None) -> str:
    config = ticket_config(directory)
    grading = config.get("grading", {})
    parts = [f"# Static-leak rubric: {seq_id} {ticket}\n",
             "For the scorer only. Never shown to the prober.\n", HOW_TO_SCORE]

    hints = directory / "hints.md"
    parts.append("## Required facts (the ticket's hint file: the facts a solver needs, in plain words)\n")
    parts.append(hints.read_text().strip() + "\n" if hints.is_file() else "(no hints.md)\n")

    parts.append("## Graded checks (ticket.toml; graded by running the patch, listed for context)\n")
    for key in ("fail_to_pass", "pass_to_pass", "regression"):
        names = grading.get(key, [])
        parts.append(f"- **{key}**: " + (", ".join(f"`{n}`" for n in names) if names else "(none)"))
    names, source = l_checks(directory, design, None)
    parts.append(f"- **L checks** ({source}): " + ", ".join(f"`{n}`" for n in names))
    parts.append("")

    bads = config.get("known_bad", [])
    if bads:
        parts.append("## Known-bad variants (plausible wrong fixes, and why they fail)\n")
        for bad in bads:
            fails = ", ".join(bad.get("must_fail", []))
            parts.append(f"- `{bad.get('name')}`: {bad.get('evidence', '')} (fails: {fails})")
        parts.append("")

    if design and design.is_file():
        before, hardening = split_design(design.read_text())
        if hardening:
            parts.append("## Design, hardened section (and any later version; describes the start state the prober read)\n")
            parts.append(_demote(hardening) + "\n")
            parts.append("## Design, pre-hardening text (may be stale where the section above changed it)\n")
        else:
            parts.append("## Design\n")
        parts.append(_demote(before) + "\n")
    else:
        parts.append(f"## Design\n\n(no design file found at {design})\n")
    return "\n".join(parts)


def _demote(markdown: str) -> str:
    """Push headings two levels down so the design nests under the rubric's sections."""
    return re.sub(r"^(#{1,4}) ", lambda m: "#" * (len(m.group(1)) + 2) + " ", markdown, flags=re.M)


# --- paths ---------------------------------------------------------------------------------------

def default_out() -> Path:
    return Path(os.environ.get("TMPDIR", tempfile.gettempdir())) / "static_leak"


def out_root(args: argparse.Namespace) -> Path:
    return Path(args.out).expanduser().resolve() if args.out else default_out()


def design_path(args: argparse.Namespace, seq_id: str, ticket: str) -> Path:
    directory = Path(args.design).resolve() if getattr(args, "design", None) else ROOT / "docs" / "design" / seq_id / "tickets"
    return directory / f"{ticket}.md"


def run_dirs(ticket_dir: Path) -> list[Path]:
    """The runs of a ticket: run-*/ when there are several, else the ticket directory itself."""
    runs = sorted((p for p in ticket_dir.glob("run-*") if p.is_dir()), key=lambda p: int(p.name.split("-")[1]))
    return runs or [ticket_dir]


# --- prepare -------------------------------------------------------------------------------------

def prepare(args: argparse.Namespace) -> int:
    seq_dir = Path(args.sequence).resolve()
    atlas = compile_atlas.load(seq_dir)
    tickets = atlas.order if args.all else args.tickets
    if not tickets:
        raise SystemExit("name the tickets, or pass --all")
    out = out_root(args)
    trees = Path(args.trees).resolve() if args.trees else out.parent / (out.name + "_trees")
    if trees == out or out in trees.parents or trees in out.parents:
        raise SystemExit("--trees and --out must not contain each other (the prober must not see the rubric)")
    seq_id = atlas.seq.id
    for ticket in tickets:
        directory = atlas.tickets[ticket].directory
        tree = trees / f"{seq_id}-{ticket}"
        files = build_tree(atlas, ticket, tree)
        work = out / seq_id / ticket
        work.mkdir(parents=True, exist_ok=True)
        request = (directory / "ticket.md").read_text().strip()
        prompt = f"# Request\n\n{request}\n\n# Your task\n\n{INSTRUCTION}\n\n{ANSWER_FORMAT}"
        rubric_path = work / "rubric.md"
        rubric_path.write_text(rubric(seq_id, ticket, directory, design_path(args, seq_id, ticket)))
        runs = [work] if args.runs == 1 else [work / f"run-{i}" for i in range(1, args.runs + 1)]
        for run in runs:
            run.mkdir(parents=True, exist_ok=True)
            answer, patch, score = run / "probe_answer.md", run / "patch.diff", run / "score.json"
            (run / "probe_prompt.md").write_text(prompt)
            (run / "prober_brief.md").write_text(PROBER_RULES.format(tree=tree, answer=answer, patch=patch, prompt=prompt))
            (run / "scorer_brief.md").write_text(SCORER_BRIEF.format(answer=answer, patch=patch, rubric=rubric_path,
                                                                     tree=tree, score=score))
        (work / "meta.json").write_text(json.dumps({"sequence": seq_id, "ticket": ticket, "tree": str(tree),
                                                    "tree_files": files, "runs": args.runs,
                                                    "state": atlas.order[:atlas.order.index(ticket)]},
                                                   indent=2) + "\n")
        where = work if args.runs == 1 else f"{work}/run-1..{args.runs}"
        print(f"{ticket}: tree {tree} ({files} files); briefs in {where}")
    return 0


# --- grade ---------------------------------------------------------------------------------------

APPLY_LADDER = [
    ("clean", ["git", "apply", "--whitespace=nowarn"]),
    ("recount", ["git", "apply", "--whitespace=nowarn", "--recount"]),
    ("recount, context 1", ["git", "apply", "--whitespace=nowarn", "--recount", "-C1"]),
    ("recount, ignoring whitespace", ["git", "apply", "--whitespace=nowarn", "--recount", "-C1", "--ignore-whitespace"]),
    ("fuzz", ["patch", "-p1", "-t", "-N", "--fuzz=3", "-i"]),
]


def _git(tree: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "probe",
           "GIT_AUTHOR_EMAIL": "probe@localhost", "GIT_COMMITTER_NAME": "probe", "GIT_COMMITTER_EMAIL": "probe@localhost"}
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args], cwd=tree,
                          input=stdin, capture_output=True, text=True, env=env)


def normalize_patch(atlas, ticket: str, patch: Path, applied: Path) -> tuple[str, str, list[str]]:
    """Apply a hand-written diff to a fresh start state, trying git apply, then --recount, then
    less context, then ignoring whitespace in context, then patch(1) with fuzz (no rejected hunk
    allowed); write the result as a clean
    `git diff` to `applied`. Returns (method, error, changed files); method "failed" if none applied."""
    text = patch.read_text(errors="replace")
    if not text.endswith("\n"):
        text += "\n"
    with tempfile.TemporaryDirectory(prefix="leakprobe-") as tmp:
        tree = Path(tmp) / "tree"
        build_tree(atlas, ticket, tree)
        _git(tree, "init", "-q")
        _git(tree, "add", "-A")
        _git(tree, "commit", "-q", "-m", "start")
        src = Path(tmp) / "patch.diff"
        src.write_text(text)
        errors = []
        for method, cmd in APPLY_LADDER:
            _git(tree, "reset", "-q", "--hard")
            _git(tree, "clean", "-fdq")
            done = subprocess.run(cmd + [str(src)], cwd=tree, capture_output=True, text=True)
            rejects = [p for p in tree.rglob("*.rej")]
            if done.returncode == 0 and not rejects:
                for leftover in tree.rglob("*.orig"):
                    leftover.unlink()
                _git(tree, "add", "-A")
                diff = _git(tree, "diff", "--cached", "--binary", "HEAD").stdout
                files = _git(tree, "diff", "--cached", "--name-only", "HEAD").stdout.split()
                if not diff.strip():
                    return "failed", "the patch applies but changes nothing", []
                applied.write_text(diff)
                return method, "", files
            errors.append(f"{method}: {(done.stderr or done.stdout).strip()[:300]}")
        return "failed", " | ".join(errors), []


def grade_run(stack, atlas, ticket: str, run: Path, lset: list[str], lsource: str) -> dict:
    patch, applied = run / "patch.diff", run / "patch.applied.diff"
    result = {"ticket": ticket, "run": run.name if run.name.startswith("run-") else "run-1", "patch": str(patch), "l_source": lsource, "l_checks": lset}
    method, error, files = normalize_patch(atlas, ticket, patch, applied)
    result.update(apply=method, apply_error=error, patch_files=files)
    if method == "failed":
        result.update(checks=[], l_passed=0, l_total=len(lset), verdict="HOLDS", reward=0,
                      note="the patch did not apply; nothing was graded")
        return result
    start = time.monotonic()
    timings = stack.start_state(ticket, discard=True)
    note = None
    try:
        note = stack.apply_action(ticket, f"patch:{applied}")
    except SystemExit as exc:   # the patch's own deploy failed: graded anyway, as a trial would be
        note = f"solve.sh (apply + deploy) failed: {str(exc)[:300]}"
        if hasattr(stack, "step_for"):   # compose stacks grade from a step; atlas stacks need nothing
            stack.step = stack.step_for("reference")
    graded = stack.grade(ticket)
    grading = atlas.tickets[ticket].full_grading
    groups = {**{t: "pass_to_pass" for t in grading["pass_to_pass"]}, **{t: "fail_to_pass" for t in grading["fail_to_pass"]}}
    outcomes = {name: outcome for name, (_, outcome) in graded["outcomes"].items()}
    checks = [{"name": name, "group": groups.get(name, group), "outcome": outcome,
               "l": any(matches(c, name) for c in lset)}
              for name, (group, outcome) in sorted(graded["outcomes"].items())]
    l_state = {}
    for check in lset:
        found = [o for n, o in outcomes.items() if matches(check, n)]
        l_state[check] = "missing" if not found else ("passed" if all(o == "passed" for o in found) else "failed")
    l_passed = sum(1 for o in l_state.values() if o == "passed")
    result.update(checks=checks, l_outcomes=l_state, l_passed=l_passed, l_total=len(lset),
                  verdict=verdict(l_passed, len(lset)), reward=graded["reward"], grader_error=graded.get("error", ""),
                  solve_note=note or "", timings=timings, grade_seconds=graded["seconds"],
                  seconds=round(time.monotonic() - start, 1))
    (run / "grade.log").write_text(graded.get("log", ""))
    return result


def print_grade(result: dict) -> None:
    print(f"\n{result['ticket']} {result['run']}: {result['verdict']}  L checks passed {result['l_passed']}/{result['l_total']}"
          f"  reward {result.get('reward')}  apply: {result['apply']}  ({result.get('seconds', 0)}s)")
    print(f"  L checks from {result['l_source']}")
    if result["apply"] == "failed":
        print(f"  apply error: {result['apply_error']}")
    for note in (result.get("solve_note"), result.get("grader_error")):
        if note:
            print(f"  note: {note}")
    for check in result["checks"]:
        print(f"  {'L' if check['l'] else ' '} {check['outcome']:8} {check['group']:13} {check['name']}")
    missing = [c for c, o in result.get("l_outcomes", {}).items() if o == "missing"]
    if missing:
        print("  L checks not reported by the grader (counted as failed): " + ", ".join(missing))


def grade(args: argparse.Namespace) -> int:
    if args.remote:
        return remote(args)
    if sys.platform == "darwin" and not args.allow_mac:
        raise SystemExit("grading runs Docker: run it on a build box, or from here with --remote <ssh-alias> "
                         "(scripts/qa/README.md)")
    import devstack  # noqa: E402  (scripts/atlas)
    seq_dir = Path(args.sequence).resolve()
    atlas = compile_atlas.load(seq_dir)
    seq_id = atlas.seq.id
    out = out_root(args) / seq_id
    tickets = args.tickets or sorted(p.name for p in out.iterdir() if p.is_dir())
    jobs = []
    for ticket in tickets:
        if ticket not in atlas.tickets:
            raise SystemExit(f"unknown ticket {ticket}; known: {', '.join(atlas.order)}")
        runs = [r for r in run_dirs(out / ticket) if (r / "patch.diff").is_file()
                and (not args.run or r.name in args.run)]
        if not runs:
            print(f"{ticket}: no patch.diff under {out / ticket}; skipped")
        jobs += [(ticket, r) for r in runs]
    if not jobs:
        return 1
    name = args.name or f"leakprobe-{seq_id}"
    stack = devstack.make_stack(seq_dir, Path(args.work) if args.work else None, name)
    brought_up = False
    try:
        stack.require_up()
    except SystemExit:
        if not args.up:
            raise SystemExit(f"stack {name} is not up; pass --up (and --down to remove it afterwards)")
        stack.up()
        brought_up = True
    try:
        for ticket, run in jobs:
            directory = atlas.tickets[ticket].directory
            lset, lsource = l_checks(directory, design_path(args, seq_id, ticket), args.l_check)
            print(f"[leakprobe] grading {ticket} {run.name}", flush=True)
            result = grade_run(stack, atlas, ticket, run, lset, lsource)
            (run / "grade.json").write_text(json.dumps(result, indent=1) + "\n")
            print_grade(result)
    finally:
        if args.down or (brought_up and not args.keep):
            main_container = stack.container("main") if hasattr(stack, "container") else None
            if main_container:
                # the mounted working tree and logs are written by the container (root-owned on Linux)
                subprocess.run(["docker", "exec", "-u", "0", main_container, "sh", "-c",
                                "rm -rf /app/* /app/.[!.]* /logs/verifier/* /logs/agent/* 2>/dev/null; true"],
                               capture_output=True)
            stack.down()
            if args.rmi:
                images = subprocess.run(["docker", "images", "-q", "--filter", f"reference={name}-*"],
                                        capture_output=True, text=True).stdout.split()
                if images:
                    subprocess.run(["docker", "rmi", "-f", *sorted(set(images))], capture_output=True)
            if getattr(stack, "work", None):
                shutil.rmtree(stack.work, ignore_errors=True)
            print(f"[leakprobe] {name} removed{' with its images' if args.rmi else ''}", flush=True)
    return 0


# --- remote --------------------------------------------------------------------------------------

RSYNC_EXCLUDES = [".git/", "/jobs/", "/build/", ".venv/", "* 2*", ".env", "__pycache__/", "node_modules/"]


def _ssh(alias: str, command: str, *, check: bool = True, timeout: int = 120) -> subprocess.CompletedProcess:
    done = subprocess.run(["ssh", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30", alias, command],
                          capture_output=True, text=True, timeout=timeout)
    if check and done.returncode != 0:
        raise SystemExit(f"ssh {alias} failed ({done.returncode}): {done.stderr.strip()[-1000:]}")
    return done


def _rsync(*args: str) -> None:
    done = subprocess.run(["rsync", "-az", *args], capture_output=True, text=True, timeout=1800)
    if done.returncode != 0:
        raise SystemExit(f"rsync failed: {done.stderr.strip()[-1000:]}")


def remote(args: argparse.Namespace) -> int:
    """Sync the repository (this sequence only, of sequences/) and the patches to the box, run
    `grade` there in the background, wait for it, and copy the results back."""
    alias, rdir = args.remote, args.remote_dir.rstrip("/")
    seq_dir = Path(args.sequence).resolve()
    seq_id = compile_atlas.load(seq_dir).seq.id
    rel_seq = seq_dir.relative_to(ROOT).as_posix()
    out = out_root(args) / seq_id
    stamp = time.strftime("%Y%m%d-%H%M%S")
    rout = f"static_leak_probe/{seq_id}-{stamp}"   # relative to the box's home directory
    log, done_file = f"{rout}/grade.log", f"{rout}/exit"

    print(f"[leakprobe] syncing the repository to {alias}:~/{rdir} (sequences/: {rel_seq} only)", flush=True)
    excludes = [f"--exclude={e}" for e in RSYNC_EXCLUDES]
    _rsync(*excludes, "--include=/sequences/", f"--include=/{rel_seq}/***", "--exclude=/sequences/*",
           f"{ROOT}/", f"{alias}:{rdir}/")
    _ssh(alias, f"mkdir -p {rout}/{seq_id}")
    tickets = args.tickets or sorted(p.name for p in out.iterdir() if p.is_dir())
    for ticket in tickets:
        _rsync("--include=*/", "--include=patch.diff", "--exclude=*", f"{out / ticket}/", f"{alias}:{rout}/{seq_id}/{ticket}/")

    flags = ["--up", "--down"] + (["--rmi"] if args.rmi else [])
    flags += [f"--l-check={c}" for c in args.l_check or []] + [f"--run={r}" for r in args.run or []]
    if args.name:
        flags.append(f"--name={args.name}")
    inner = (f"cd ~/{rdir} && export PATH=$HOME/.local/bin:$PATH && python3.12 scripts/qa/static_leak_probe.py grade "
             f"{rel_seq} {' '.join(tickets)} --out ~/{rout} {' '.join(shlex.quote(f) for f in flags)}")
    # detached: every fd of the background job redirected, so ssh returns at once
    _ssh(alias, f"setsid nohup bash -c {shlex.quote(f'{inner} > ~/{log} 2>&1; echo $? > ~/{done_file}')} "
                f"> /dev/null 2>&1 < /dev/null &")
    print(f"[leakprobe] grading on {alias} in the background; log ~/{log}", flush=True)

    start, last = time.monotonic(), ""
    while True:
        time.sleep(30)
        try:
            state = _ssh(alias, f"cat ~/{done_file} 2>/dev/null; echo ---; tail -n 1 ~/{log} 2>/dev/null", check=False)
        except subprocess.TimeoutExpired:
            continue
        if state.returncode != 0:
            continue   # a dropped connection: try again
        code, _, tail = state.stdout.partition("---")
        if tail.strip() and tail.strip() != last:
            last = tail.strip()
            print(f"[leakprobe] {int(time.monotonic() - start)}s: {last[:200]}", flush=True)
        if code.strip():
            break
    _rsync("--include=*/", "--include=grade.json", "--include=grade.log", "--include=patch.applied.diff",
           "--exclude=*", f"{alias}:{rout}/{seq_id}/", f"{out}/")
    output = _ssh(alias, f"cat ~/{log}", check=False).stdout
    (out / f"remote-grade-{stamp}.log").write_text(output)
    print(output[-12000:])
    if not args.keep_remote:
        _ssh(alias, f"rm -rf ~/{rout}; rmdir ~/static_leak_probe 2>/dev/null; true", check=False)
    return int(code.strip() or 1)


# --- table ---------------------------------------------------------------------------------------

PROSE_ORDER = {"read": 3, "inferred": 2, "hedged": 1, "none": 0}


def table(args: argparse.Namespace) -> int:
    seq_id = Path(args.sequence).resolve().name
    out = out_root(args) / seq_id
    rows = ["| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) | Prose | Prose fails gate | "
            "Run-only facts found | Cause found | Files that gave away run-only facts |",
            "|---|---|---|---|---|---|---|---|---|"]
    for ticket_dir in sorted(p for p in out.iterdir() if p.is_dir()):
        grades = [json.loads((r / "grade.json").read_text()) for r in run_dirs(ticket_dir) if (r / "grade.json").is_file()]
        scores = [json.loads((r / "score.json").read_text()) for r in run_dirs(ticket_dir) if (r / "score.json").is_file()]
        if not grades and not scores:
            continue
        if grades:
            best = max(grades, key=lambda g: (g["verdict"] == "LEAK", g["l_passed"]))
            ticket_verdict = best["verdict"]
            passed = ", ".join(f"{g['l_passed']}/{g['l_total']}" + (" (no apply)" if g["apply"] == "failed" else "")
                               for g in grades)
            rewards = ", ".join(str(g.get("reward")) for g in grades)
        else:
            ticket_verdict, passed, rewards = "(not graded)", "-", "-"
        prose = max((s.get("prose", "-") for s in scores), key=lambda p: PROSE_ORDER.get(p, -1), default="-")
        fails = "yes" if any(s.get("prose_fails_gate") == "yes" for s in scores) else (scores[0].get("prose_fails_gate", "-") if scores else "-")
        found = "/".join(str(s.get("run_only_facts_found")) for s in scores) or "-"
        cause = "/".join(str(s.get("cause_found")) for s in scores) or "-"
        leaks = sorted({p.split(":")[0] for s in scores for i in s.get("items", []) if i.get("found") in ("yes", "partial")
                        and i.get("kind") == "run_only_fact" for p in i.get("leaked_by", [])})
        rows.append(f"| {ticket_dir.name} | {ticket_verdict} | {passed} | {rewards} | {prose} | {fails} | {found} | {cause} | "
                    + (", ".join(f"`{p}`" for p in leaks) or "-") + " |")
    print("\n".join(rows))
    return 0


# --- main ----------------------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="build start states and write the probe and rubric files")
    p.add_argument("sequence")
    p.add_argument("tickets", nargs="*")
    p.add_argument("--all", action="store_true", help="every ticket of the sequence")
    p.add_argument("--runs", type=int, default=1, help="prober runs per ticket (default 1; >1 writes run-1..run-N)")
    p.add_argument("--out", help="briefs, answers, patches and scores (default $TMPDIR/static_leak)")
    p.add_argument("--trees", help="start-state trees (default: <out>_trees, beside --out)")
    p.add_argument("--design", help="directory of the ticket design files (default docs/design/<seq>/tickets)")
    p.set_defaults(func=prepare)
    g = sub.add_parser("grade", help="apply each run's patch.diff to the start state and run the real grader")
    g.add_argument("sequence")
    g.add_argument("tickets", nargs="*", help="default: every ticket directory under <out>/<seq>")
    g.add_argument("--out")
    g.add_argument("--design")
    g.add_argument("--run", action="append", help="grade only this run directory (run-2, ...); repeatable")
    g.add_argument("--l-check", action="append", help="the L checks (overrides ticket.toml and the design); repeatable")
    g.add_argument("--remote", metavar="SSH_ALIAS", help="sync to this box and grade there (never Docker on the Mac)")
    g.add_argument("--remote-dir", default="SWE-Odyssey", help="the repository on the box, under ~ (default SWE-Odyssey)")
    g.add_argument("--keep-remote", action="store_true", help="keep ~/static_leak_probe/<run> on the box")
    g.add_argument("--name", help="devstack name (default leakprobe-<seq>)")
    g.add_argument("--work", help="devstack work dir (default devstack's)")
    g.add_argument("--up", action="store_true", help="bring the stack up if it is not (and remove it afterwards)")
    g.add_argument("--down", action="store_true", help="remove the stack afterwards even if it was up before")
    g.add_argument("--keep", action="store_true", help="keep a stack this command brought up")
    g.add_argument("--rmi", action="store_true", help="with the stack, also remove its images")
    g.add_argument("--allow-mac", action="store_true", help=argparse.SUPPRESS)
    g.set_defaults(func=grade)
    t = sub.add_parser("table", help="print a markdown table of the verdicts and scores")
    t.add_argument("sequence")
    t.add_argument("--out")
    t.set_defaults(func=table)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
