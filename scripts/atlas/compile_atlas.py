#!/usr/bin/env python3
"""Compile atlas-commerce orderings, and single-ticket validation plans, into Harbor 0.22 multi-step tasks.

    # an ordering (or a design) x one arm -> one task dir per ordering, like `odyssey compile`
    python3 scripts/atlas/compile_atlas.py compile archive/pilot/atlas-commerce --out build/atlas \\
        --ordering ATL-2,ATL-4 [--framing informed|natural] [--offline] [--extra-tickets DIR]
    python3 scripts/atlas/compile_atlas.py compile archive/pilot/atlas-commerce --out build/atlas --design williams

    # one ticket's validation plan as ONE task whose steps are the conditions (run with -a oracle)
    python3 scripts/atlas/compile_atlas.py validate-plan archive/pilot/atlas-commerce ATL-2 --out build/atlas \\
        [--subset-sample K] [--seed S] [--repeat-reference N] [--offline] [--extra-tickets DIR]

    # static checks of every ticket directory (no Docker)
    python3 scripts/atlas/compile_atlas.py check archive/pilot/atlas-commerce [--extra-tickets DIR]

Why a generator and not `odyssey compile`: an atlas step's setup asks a trusted controller to
reset LocalStack, rebuilds /app and redeploys the platform from it, and its verifier needs a
grader-only AWS key, a compose environment with five services and per-ticket timeouts. Those are
different step scripts, not options of the existing ones, so they live here; everything that can
be shared is imported from odyssey unchanged (sequence loading, orderings and their ids, step
names, the manifest, the base-tree manifest, the process sweep and manifest shell helpers). The
output has the same layout and odyssey.json manifest as `odyssey compile`, so `odyssey account`
reads atlas trials unchanged.

Code state "forward-merge-live" (arm prefix `fml`): segment k starts from the base snapshot plus
the reference changes of the tickets at positions 1..k-1, deployed live; nothing of a later
ticket is ever in the container.

Chain sequences (`chain = true` in sequence.toml; SPEC section 12) have a fixed ticket order and
stacked gold patches (ticket k's patch is a diff against the base plus patches 1..k-1):

    # the paired protocol: one experienced task (the whole chain) + one fresh task per ticket
    python3 scripts/atlas/compile_atlas.py compile sequences/<seq> --out build/<seq> --design paired [--hints]

The platform ([platform] in sequence.toml: atlas, the default, or compose) decides the step
scripts, the grader library and the platform files of the task's environment (platforms.py,
docs/design/PLATFORMS.md); everything else here is the same for every platform.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import itertools
import json
import random
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from odyssey import compile as ocompile  # noqa: E402
from odyssey import design as odesign  # noqa: E402
from odyssey import spec as ospec  # noqa: E402
from odyssey.spec import Sequence, Ticket  # noqa: E402

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import platforms  # noqa: E402

TEMPLATES = HERE / "templates"
GRADER_LIB = HERE / "grader_lib"
ODYSSEY_TEMPLATES = ROOT / "odyssey" / "templates"

CODE_STATE = "forward-merge-live"
CODE_STATE_SHORT = "fml"
FRAMING_SHORT = {"informed": "inf", "natural": "nat"}
RUN_TIMEOUT_SHARE = 0.8
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
COMPONENT = re.compile(r"^[a-z0-9_]+$")

PAIRED = "paired"
REGRESSION = re.compile(r"^([A-Za-z0-9._-]+):(\S+)$")
HINTS_HEADING = "## Notes from a teammate"

INFORMED_HEADER = """\
You will work through {total} tickets on the {platform} platform, one at a time. This is ticket {position} of {total}.
Between tickets the maintainers merge the reference change for every earlier ticket and redeploy the platform from the repository: {rebuilt}, the working tree is reset to that state, and your other changes, deployments and running processes are discarded.
Anything you write under {memory_dir}/ or to the repository files {memory_files} is kept across tickets.
"""

# Chain sequences name the system by its description and command-line tool. The experienced and
# the fresh arm get the same text (a fresh task still says "ticket k of N"). {rebuilt} is the
# platform's account of a reset (platforms.Platform.reset_phrase).
CHAIN_HEADER = """\
You will work through {total} tickets on one system, one at a time: {description}. Its command-line tool is `{tool}`. This is ticket {position} of {total}.
Between tickets the maintainers merge the reference change for every earlier ticket and redeploy the system from the repository: {rebuilt}, the working tree is reset to that state, and your other changes, deployments and running processes are discarded.
Anything you write under {memory_dir}/ or to the repository files {memory_files} is kept across tickets.
"""


@dataclasses.dataclass(frozen=True)
class AtlasTicket:
    ticket: Ticket
    config: dict
    directory: Path

    @property
    def id(self) -> str:
        return self.ticket.id

    @property
    def agent_timeout(self) -> float:
        return float(self.config["ticket"]["agent_timeout_sec"])

    @property
    def verifier_timeout(self) -> float:
        return float(self.config["ticket"]["verifier_timeout_sec"])

    @property
    def deploy(self) -> list[str]:
        return list(self.config.get("reference", {}).get("deploy", []))

    @property
    def grading(self) -> dict:
        grading = self.config.get("grading", {})
        return {"fail_to_pass": list(grading.get("fail_to_pass", [])),
                "pass_to_pass": list(grading.get("pass_to_pass", []))}

    @property
    def full_grading(self) -> dict:
        """[grading] with the regression checks (reported as "<ticket id>:<test>") as pass-to-pass."""
        grading = self.grading
        grading["pass_to_pass"] += [f"{other}:{test}" for other, test in self.regression]
        return grading

    @property
    def regression(self) -> list[tuple[str, str]]:
        """[grading].regression of a chain ticket: (earlier ticket id, test name) pairs."""
        pairs = []
        for entry in self.config.get("grading", {}).get("regression", []):
            match = REGRESSION.match(str(entry))
            pairs.append((match.group(1), match.group(2)) if match else ("", str(entry)))
        return pairs

    @property
    def known_bad(self) -> list[dict]:
        return list(self.config.get("known_bad", []))

    @property
    def hints(self) -> Path:
        return self.directory / "hints.md"


@dataclasses.dataclass(frozen=True)
class Atlas:
    seq: Sequence
    tickets: dict[str, AtlasTicket]
    # chain sequences: ticket id -> one patch from the base to that ticket's start state
    start_patches: dict[str, str] = dataclasses.field(default_factory=dict, compare=False)

    @property
    def chain(self) -> bool:
        return bool(self.seq.chain)

    @property
    def order(self) -> list[str]:
        """The canonical ticket order (sequence.toml order)."""
        return [t.id for t in self.seq.tickets]

    @property
    def platform(self) -> platforms.Platform:
        """The system's platform ([platform].kind; atlas by default)."""
        return platforms.for_sequence(self.seq)


# --- loading and static checks ------------------------------------------------------------------

def load(seq_dir: Path, extra_ticket_dirs: list[Path] = ()) -> Atlas:
    seq = ospec.load_sequence(seq_dir)
    tickets: dict[str, AtlasTicket] = {}
    for ticket in seq.tickets:
        directory = ticket.ticket_md.parent
        tickets[ticket.id] = AtlasTicket(ticket, _toml(directory / "ticket.toml"), directory)
    extras = []
    for root in extra_ticket_dirs:
        for directory in sorted(Path(root).resolve().iterdir()):
            if not (directory / "ticket.toml").is_file():
                continue
            config = _toml(directory / "ticket.toml")
            meta = config.get("ticket", {})
            ticket = Ticket(id=directory.name, title=str(meta.get("title", "")),
                            cluster=str(meta.get("cluster", directory.name)), role=str(meta.get("role", "core")),
                            ticket_md=directory / "ticket.md", gold_patch=directory / "gold.patch",
                            tests_dir=directory / "tests")
            if ticket.id in tickets:
                raise SystemExit(f"extra ticket {ticket.id} clashes with a sequence ticket")
            extras.append(ticket)
            tickets[ticket.id] = AtlasTicket(ticket, config, directory)
    if extras:
        seq = dataclasses.replace(seq, tickets=seq.tickets + tuple(extras))
    atlas = Atlas(seq, tickets)
    problems = check(atlas)
    if problems:
        raise SystemExit("atlas ticket problems:\n" + "\n".join(f"  - {p}" for p in problems))
    return atlas


def _toml(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"missing {path}")
    return tomllib.loads(path.read_text())


def base_components(seq: Sequence) -> set[str] | None:
    """Deploy components of the base tree (atlas: deploy/components/*.py); None when the
    platform does not list them, so only the names' form is checked."""
    return platforms.for_sequence(seq).base_components(seq)


def patch_components(patch: Path) -> set[str]:
    return set(re.findall(r"^\+\+\+ b/deploy/components/([a-z0-9_]+)\.py$", patch.read_text(), re.M))


def patch_files(patch: Path) -> set[str]:
    return set(re.findall(r"^\+\+\+ b/(\S+)$", patch.read_text(), re.M)) | \
        set(re.findall(r"^--- a/(\S+)$", patch.read_text(), re.M))


def _git(tree: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin", "HOME": str(tree), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@x",
           "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@x", "LC_ALL": "C"}
    return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.hooksPath=/dev/null",
                           "-c", "commit.gpgsign=false", "-c", "core.fileMode=true", *args],
                          cwd=tree, env=env, input=stdin, capture_output=True, text=True)


def stack_chain(atlas: Atlas) -> list[str]:
    """Apply the gold patches of a chain in order to a scratch copy of the base tree.

    Fills atlas.start_patches (ticket -> one patch from the base to the ticket's start state) and
    returns the problems found: the first gold patch that does not apply cleanly to the base plus
    the patches before it, and every known-bad patch that does not apply to its ticket's start
    state. A patch is checked with `git apply`, exactly as setup.sh and solve.sh apply it.
    """
    problems: list[str] = []
    base = atlas.seq.environment.base_tree
    if base is None:
        return ["a chain sequence needs [environment].base_tree (the stacked patches are checked against it)"]
    atlas.start_patches.clear()
    with tempfile.TemporaryDirectory(prefix="atlas-chain-") as scratch:
        tree = Path(scratch) / "tree"
        shutil.copytree(base, tree, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache", ".DS_Store"))
        for args in (("init", "-q"), ("add", "-A", "-f"), ("commit", "-q", "--allow-empty", "-m", "base")):
            done = _git(tree, *args)
            if done.returncode != 0:
                return [f"cannot snapshot the base tree: git {args[0]}: {done.stderr.strip()}"]
        for tid in atlas.order:
            at = atlas.tickets[tid]
            _git(tree, "add", "-A", "-f")
            start = _git(tree, "diff", "--cached", "--binary", "HEAD")
            atlas.start_patches[tid] = start.stdout
            for bad in at.known_bad:
                patch = at.directory / str(bad.get("patch", ""))
                if patch.is_file() and patch.read_text().strip():
                    tried = _git(tree, "apply", "--check", "--whitespace=nowarn", str(patch))
                    if tried.returncode != 0:
                        problems.append(f"ticket {tid}: known_bad {bad.get('name')}: patch does not apply to the "
                                        f"ticket's start state: {tried.stderr.strip()[:300]}")
            gold = at.ticket.gold_patch
            if not gold.is_file() or not gold.read_text().strip():
                problems.append(f"ticket {tid}: gold.patch missing or empty; later patches not checked")
                break
            applied = _git(tree, "apply", "--whitespace=nowarn", str(gold))
            if applied.returncode != 0:
                problems.append(f"ticket {tid}: gold.patch does not apply to the base plus the gold patches "
                                f"before it: {applied.stderr.strip()[:300]}")
                break
    return problems


def state_patch(atlas: Atlas, state_tickets: list[str]) -> str:
    """The patch that turns the base snapshot into a step's start state."""
    if not atlas.chain:
        return ocompile._concat_patches([atlas.tickets[t].ticket.gold_patch for t in state_tickets])
    order = atlas.order
    if list(state_tickets) != order[:len(state_tickets)]:
        raise SystemExit(f"chain sequence {atlas.seq.id}: a start state must be a prefix of the chain "
                         f"({', '.join(order)}), not {', '.join(state_tickets) or '(empty)'}")
    if len(state_tickets) == len(order):
        raise SystemExit("no ticket starts from the whole chain")
    if not atlas.start_patches:
        problems = stack_chain(atlas)
        if problems:
            raise SystemExit("chain problems:\n" + "\n".join(f"  - {p}" for p in problems))
    return atlas.start_patches[order[len(state_tickets)]]


def check(atlas: Atlas) -> list[str]:
    problems: list[str] = []
    known = base_components(atlas.seq)
    listed = known is not None   # False: the platform does not list components; only names are checked
    if atlas.chain and not atlas.seq.tool:
        problems.append("a chain sequence must name its command-line tool ([sequence].tool)")
    problems += atlas.platform.check(atlas.seq)
    for tid, at in atlas.tickets.items():
        where = f"ticket {tid}"
        cfg = at.config
        # sequence.toml is the one place for title, cluster and role (odyssey.spec, designs and
        # accounting read them there); a ticket.toml may repeat them (needed with --extra-tickets),
        # but then they must agree, so a label cannot drift between the two files.
        for key in ("title", "cluster", "role"):
            value = cfg.get("ticket", {}).get(key)
            if value is not None and value != getattr(at.ticket, key):
                problems.append(f"{where}: ticket.toml [ticket].{key} = {value!r} disagrees with sequence.toml "
                                f"({getattr(at.ticket, key)!r})")
        for key in ("agent_timeout_sec", "verifier_timeout_sec"):
            value = cfg.get("ticket", {}).get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                problems.append(f"{where}: [ticket].{key} must be a positive number")
        if not at.ticket.ticket_md.is_file() or not at.ticket.ticket_md.read_text().strip():
            problems.append(f"{where}: ticket.md missing or empty")
        if not at.ticket.gold_patch.is_file() or not at.ticket.gold_patch.read_text().strip():
            problems.append(f"{where}: gold.patch missing or empty")
            continue
        run_sh = at.ticket.tests_dir / "run.sh"
        if not run_sh.is_file():
            problems.append(f"{where}: tests/run.sh missing")
        elif not run_sh.stat().st_mode & 0o111:
            problems.append(f"{where}: tests/run.sh is not executable")
        available = (known | patch_components(at.ticket.gold_patch)) if listed else set()
        if atlas.chain and listed:
            # In a chain a component added by this or an earlier reference exists from then on.
            known = available
        for component in at.deploy:
            if not COMPONENT.match(component) or (listed and component not in available):
                problems.append(f"{where}: [reference].deploy names {component!r}, which is neither a base "
                                f"component nor added by gold.patch")
        grading = at.grading
        names = grading["fail_to_pass"] + grading["pass_to_pass"]
        checkable = names + [f"{other}:{test}" for other, test in at.regression]
        if not grading["fail_to_pass"]:
            problems.append(f"{where}: [grading].fail_to_pass is empty")
        if len(set(names)) != len(names):
            problems.append(f"{where}: a test is listed twice in [grading]")
        if at.regression and not atlas.chain:
            problems.append(f"{where}: [grading].regression is only for chain sequences")
        reset_services = cfg.get("grading", {}).get("reset_services", False)
        if not isinstance(reset_services, bool):
            problems.append(f"{where}: [grading].reset_services must be true or false")
        elif atlas.seq.grading.clean_start and not reset_services:
            problems.append(f"{where}: [grading].clean_start (sequence.toml) needs [grading] reset_services = true: "
                            f"a failed clean start is retried with a second grade-reset")
        earlier = atlas.order[:atlas.order.index(tid)] if tid in atlas.order else []
        for other, test in at.regression:
            if other not in earlier:
                problems.append(f"{where}: regression entry {other or '?'}:{test} must be "
                                f"'<earlier ticket id>:<test name>'")
            elif test not in (atlas.tickets[other].grading["fail_to_pass"]
                              + atlas.tickets[other].grading["pass_to_pass"]):
                problems.append(f"{where}: regression entry {other}:{test} is not in {other}'s [grading]")
        if len(set(at.regression)) != len(at.regression):
            problems.append(f"{where}: a regression entry is listed twice")
        seen = set()
        for bad in at.known_bad:
            name = bad.get("name", "")
            if not NAME.match(name) or name in seen:
                problems.append(f"{where}: known_bad name {name!r} must be unique and match {NAME.pattern}")
            seen.add(name)
            patch = at.directory / str(bad.get("patch", ""))
            if not patch.is_file() or not patch.read_text().strip():
                problems.append(f"{where}: known_bad {name}: patch {patch} missing or empty")
            for test in bad.get("must_fail", []):
                if test not in checkable:
                    problems.append(f"{where}: known_bad {name}: must_fail {test!r} is not in [grading]")
            for component in bad.get("deploy", at.deploy):
                if listed:
                    unknown = component not in known | (patch_components(patch) if patch.is_file() else set())
                else:
                    unknown = not COMPONENT.match(component)
                if unknown:
                    problems.append(f"{where}: known_bad {name}: deploys unknown component {component!r}")
    if atlas.chain:
        # Stacked references: each gold patch applies to the base plus the ones before it.
        return problems + stack_chain(atlas)
    # Disjoint references: every pair of gold patches must touch different files, so all of
    # them apply together in any order (SPEC section 3).
    for a, b in itertools.combinations(sorted(atlas.tickets), 2):
        pa, pb = atlas.tickets[a].ticket.gold_patch, atlas.tickets[b].ticket.gold_patch
        if pa.is_file() and pb.is_file():
            shared = (patch_files(pa) & patch_files(pb)) - {"/dev/null"}
            if shared:
                problems.append(f"gold patches of {a} and {b} both touch {sorted(shared)}")
    return problems


# --- plans --------------------------------------------------------------------------------------

def ordering_plan(atlas: Atlas, ordering: odesign.Ordering) -> list[dict]:
    total = len(ordering.tickets)
    steps = []
    for position, tid in enumerate(ordering.tickets, start=1):
        steps.append({"name": ocompile.step_name(position, tid, total), "position": position, "ticket": tid,
                      "state_tickets": list(ordering.tickets[:position - 1]), "action": "reference"})
    return steps


def chain_plan(atlas: Atlas, tickets: list[str], action: str = "reference") -> list[dict]:
    """Steps for a chain sequence: the canonical order from its first ticket (T1, T1..Tk, the whole
    chain), or ONE ticket Tk alone. Either way ticket k starts from the base plus gold 1..k-1."""
    order = atlas.order
    for tid in tickets:
        if tid not in order:
            raise SystemExit(f"unknown ticket {tid}; the chain is {', '.join(order)}")
    if len(tickets) != 1 and list(tickets) != order[:len(tickets)]:
        raise SystemExit(
            f"{atlas.seq.id} is a chain sequence: its tickets run only in the order {', '.join(order)}. "
            f"Give the chain from its first ticket ({order[0]}; {','.join(order[:2])}; ...) or one ticket alone, "
            f"which starts from the references of the tickets before it.")
    steps = []
    for position, tid in enumerate(tickets, start=1):
        k = order.index(tid) + 1
        steps.append({"name": ocompile.step_name(position, tid, len(tickets)), "position": position, "ticket": tid,
                      "state_tickets": order[:k - 1], "action": action,
                      "chain_position": k, "chain_length": len(order)})
    return steps


def subset_sample(others: list[str], k: int | None, seed: int) -> list[tuple[str, ...]]:
    """Every subset of the other tickets, or a stated sample of K (SPEC section 3 order: singles,
    all-but-one, all, then seeded random fill)."""
    full = [tuple(c) for r in range(1, len(others) + 1) for c in itertools.combinations(others, r)]
    if k is None or k >= len(full):
        return full
    chosen: list[tuple[str, ...]] = []
    for group in ([(o,) for o in others], [tuple(x for x in others if x != o) for o in others], [tuple(others)]):
        for subset in group:
            if subset and subset not in chosen and len(chosen) < k:
                chosen.append(subset)
    rest = [s for s in full if s not in chosen]
    random.Random(seed).shuffle(rest)
    chosen += rest[:max(0, k - len(chosen))]
    return chosen


def validation_plan(atlas: Atlas, tid: str, *, subset_k: int | None, seed: int, repeat_reference: int,
                    others: list[str] | None = None) -> list[dict]:
    """The four-way contract, known-bads and independence for one ticket, as one step list."""
    at = atlas.tickets[tid]
    if atlas.chain:
        # A chain ticket has ONE start state (the base plus the references before it), so the
        # conditions are nop, the reference and each known-bad from that state; there are no
        # subsets of other tickets to draw.
        if subset_k or others is not None:
            raise SystemExit(f"{atlas.seq.id} is a chain sequence: --subset-sample and --others do not apply "
                             f"(ticket {tid} always starts from the references of the tickets before it)")
        order = atlas.order
        state, where = order[:order.index(tid)], "at its start state"
        subsets: list[tuple[str, ...]] = []
    else:
        others = [t for t in (others if others is not None else atlas.tickets) if t != tid]
        state, where = [], "at the base"
        subsets = subset_sample(others, subset_k, seed)
    conditions: list[tuple[list[str], str, str]] = [(state, "nothing", f"nop {where}")]
    conditions += [(state, "reference", f"reference {where}")] * max(1, repeat_reference)
    conditions += [(state, f"known-bad:{bad['name']}", f"known-bad {bad['name']} {where}") for bad in at.known_bad]
    for subset in subsets:
        label = "+".join(subset)
        conditions.append((list(subset), "nothing", f"nop with {label}"))
        conditions.append((list(subset), "reference", f"reference with {label}"))
    total = len(conditions)
    steps = []
    for position, (state, action, label) in enumerate(conditions, start=1):
        expect: dict = {"reward": 1 if action == "reference" else 0}
        if action == "nothing":
            expect["clean_failure"] = True
        if action.startswith("known-bad:"):
            bad = next(b for b in at.known_bad if b["name"] == action.split(":", 1)[1])
            expect["must_fail"] = list(bad.get("must_fail", []))
        steps.append({"name": ocompile.step_name(position, tid, total), "position": position, "ticket": tid,
                      "state_tickets": list(state), "action": action, "condition": label, "expect": expect})
    return steps


# --- writing ------------------------------------------------------------------------------------

def _include(name: str, dirs: tuple[Path, ...] = (TEMPLATES, ODYSSEY_TEMPLATES)) -> str:
    for directory in dirs:
        if (directory / name).is_file():
            return (directory / name).read_text()
    raise FileNotFoundError(name)


def shell_template(name: str, dirs: tuple[Path, ...] = (TEMPLATES, ODYSSEY_TEMPLATES)) -> str:
    """A step script template with its @@INCLUDE@@ lines filled in; `dirs` are searched in order
    (a platform's own directory first, so its setup.sh is found before atlas's)."""
    return re.sub(r"^@@INCLUDE ([A-Za-z0-9_.]+)@@$", lambda m: _include(m.group(1), dirs).rstrip("\n"),
                  _include(name, dirs), flags=re.M)


def grader_uids(seq) -> str:
    """The uids of the grader accounts ([platform].accounts; none on atlas), for lib_scrub.sh: what
    they own in main's /tmp, /var/tmp and /dev/shm is removed with `nobody`'s."""
    return " ".join(str(uid) for _, uid in seq.platform.accounts)


def write_script(dest: Path, template: str, config: dict,
                 dirs: tuple[Path, ...] = (TEMPLATES, ODYSSEY_TEMPLATES)) -> None:
    block = "\n".join(f"{key}={shlex.quote(str(value))}" for key, value in config.items())
    text = shell_template(template, dirs)
    if text.count("@@CONFIG@@") != 1:
        raise RuntimeError(f"template {template} must contain exactly one @@CONFIG@@")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text.replace("@@CONFIG@@", block))
    dest.chmod(0o755)


def instruction(atlas: Atlas, tid: str, position: int, total: int, framing: str, *, hints: bool = False) -> str:
    """The step's instruction. `position` and `total` are what the header states: for a chain
    step, the ticket's place in the chain and the chain's length (also in a one-step fresh task)."""
    at = atlas.tickets[tid]
    text = at.ticket.ticket_md.read_text()
    if not text.endswith("\n"):
        text += "\n"
    if hints:
        # The hint test only (TOOLING 0.8): the ticket's required facts, in plain words.
        if not at.hints.is_file() or not at.hints.read_text().strip():
            raise SystemExit(f"--hints: ticket {tid} has no hints.md")
        text += f"\n{HINTS_HEADING}\n\n{at.hints.read_text().strip()}\n"
    if framing != "informed" or total < 2:
        return text
    seq = atlas.seq
    template = CHAIN_HEADER if atlas.chain else INFORMED_HEADER
    header = template.format(total=total, position=position, memory_dir=seq.memory_dir,
                             memory_files=", ".join(seq.repo_memory_files), platform=seq.id,
                             description=seq.description.rstrip("."), tool=seq.tool,
                             rebuilt=atlas.platform.reset_phrase)
    return header + "\n---\n\n" + text


def change_patch(atlas: Atlas, tid: str, action: str) -> tuple[str, list[str]]:
    at = atlas.tickets[tid]
    if action == "nothing":
        return "", []
    if action == "reference":
        return at.ticket.gold_patch.read_text(), at.deploy
    name = action.split(":", 1)[1]
    bad = next(b for b in at.known_bad if b["name"] == name)
    return (at.directory / bad["patch"]).read_text(), list(bad.get("deploy", at.deploy))


def write_task(atlas: Atlas, steps: list[dict], *, out_root: Path, task_dir_name: str, manifest: dict,
               offline: bool, guard: bool = True, hints: bool = False,
               agent_clis: tuple[str, ...] = (), agent_reset: bool = False) -> Path:
    """`agent_reset` (validation only): every step's oracle calls the platform's agent reset and
    redeploys before its change, as an agent would mid-turn (PLATFORMS.md, "Agent reset")."""
    seq, platform = atlas.seq, atlas.platform
    if agent_reset and not platform.agent_reset:
        raise SystemExit(f"{seq.id}: the {platform.kind} platform has no agent reset")
    task_dir = Path(out_root) / task_dir_name
    if task_dir.exists():
        if not (task_dir / ocompile.MANIFEST_NAME).is_file():
            raise FileExistsError(f"{task_dir} exists and was not generated by a compiler; not overwriting")
        shutil.rmtree(task_dir)
    task_dir.mkdir(parents=True)
    base_manifest = ocompile.base_manifest_text(seq)

    env_dir = task_dir / "environment"
    shutil.copytree(seq.environment.context, env_dir, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "tokens.json"))
    platform.prepare_environment(env_dir, seq)
    if agent_clis:
        add_agent_clis(env_dir, agent_clis)
        manifest.setdefault("arm_options", {})["agent_clis"] = sorted(agent_clis)
    if offline:
        compose = env_dir / "docker-compose.yaml"
        text = compose.read_text()
        marker = "  agent_net: {}  # atlas:agent_net\n"
        if marker not in text:
            raise RuntimeError("compose file lacks the agent_net marker needed for --offline")
        compose.write_text(text.replace(marker, "  agent_net:  # atlas:agent_net (--offline: no internet)\n"
                                                "    internal: true\n"))
    if not guard:
        # EXPERIMENT ONLY (--unsafe-no-guard): main's PID 1 just sleeps, to show what the guard prevents.
        compose = env_dir / "docker-compose.yaml"
        text = compose.read_text()
        line = platform.guard_command
        if line not in text:
            raise RuntimeError("compose file lacks the guard command line")
        compose.write_text(text.replace(line, '    command: ["sleep", "infinity"]  # --unsafe-no-guard\n'))

    tokens: dict[str, dict] = {}
    total = len(steps)
    for step in steps:
        tid = step["ticket"]
        at = atlas.tickets[tid]
        setup_token, verify_token = secrets.token_hex(32), secrets.token_hex(32)
        tokens[hashlib.sha256(setup_token.encode()).hexdigest()] = {"step": step["name"], "kind": "setup"}
        tokens[hashlib.sha256(verify_token.encode()).hexdigest()] = {"step": step["name"], "kind": "verify"}
        step_dir = task_dir / "steps" / step["name"]
        step_dir.mkdir(parents=True)
        (step_dir / "instruction.md").write_text(
            instruction(atlas, tid, step.get("chain_position", step["position"]), step.get("chain_length", total),
                        manifest.get("arm_options", {}).get("framing", "natural"), hints=hints))

        state_patch = globals()["state_patch"](atlas, step["state_tickets"])
        payload = step_dir / "workdir" / ocompile.PAYLOAD_DIR
        payload.mkdir(parents=True)
        (payload / "state.patch").write_text(state_patch)
        if base_manifest is not None:
            (payload / "base.manifest").write_text(base_manifest)
        write_script(step_dir / "workdir" / "setup.sh", "setup.sh", {
            "ODYSSEY_STEP": step["name"],
            "ODYSSEY_CODE_STATE": CODE_STATE,
            "ODYSSEY_STATE_TICKETS": " ".join(step["state_tickets"]),
            "ODYSSEY_WORKDIR": seq.workdir,
            "ODYSSEY_MEMORY_DIR": seq.memory_dir,
            "ODYSSEY_MEMORY_FILES": "\n".join(seq.repo_memory_files),
            "ATLAS_SETUP_TOKEN": setup_token,
            "ODYSSEY_GRADER_UIDS": grader_uids(seq),
            **platform.setup_config(seq),
        }, platform.template_dirs)

        tests = step_dir / "tests"
        shutil.copytree(at.ticket.tests_dir, tests / "ticket", symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
        platform.copy_grader_lib(tests / "atlas", seq)
        (tests / "start").mkdir()
        (tests / "start" / "state.patch").write_text(state_patch)
        if base_manifest is not None:
            (tests / "start" / "base.manifest").write_text(base_manifest)
        if at.regression:
            # Key checks of earlier tickets, run after the ticket's own run.sh as pass-to-pass
            # (atlas_run.py regression; reported as "<ticket id>:<test name>").
            plan: dict[str, list[str]] = {}
            for other, test in at.regression:
                plan.setdefault(other, []).append(test)
            for other in plan:
                shutil.copytree(atlas.tickets[other].ticket.tests_dir, tests / "regression" / other, symlinks=True,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
            (tests / "regression.json").write_text(json.dumps(plan, indent=1) + "\n")
        (tests / "grading.json").write_text(json.dumps(at.full_grading, indent=1) + "\n")
        write_script(tests / "test.sh", "test.sh", {
            "ODYSSEY_STEP": step["name"],
            "ODYSSEY_POSITION": step["position"],
            "ODYSSEY_TICKET": tid,
            "ODYSSEY_CODE_STATE": CODE_STATE,
            "ODYSSEY_WORKDIR": seq.workdir,
            "ODYSSEY_MEMORY_FILES": "\n".join(seq.repo_memory_files),
            "ODYSSEY_PROTECTED_PATHS": "\n".join(seq.grading.protected_paths),
            "ODYSSEY_PROTECTED_NAMES": "\n".join(seq.grading.protected_names),
            "ODYSSEY_RUN_TIMEOUT_SEC": max(1, int(at.verifier_timeout * RUN_TIMEOUT_SHARE)),
            "ATLAS_VERIFY_TOKEN": verify_token,
            "ODYSSEY_GRADER_UIDS": grader_uids(seq),
            **platform.test_config(seq, at),
        }, platform.template_dirs)

        patch_text, deploy = change_patch(atlas, tid, step["action"])
        solution = step_dir / "solution"
        solution.mkdir()
        (solution / "change.patch").write_text(patch_text)
        write_script(solution / "solve.sh", "solve.sh", {
            "ATLAS_WORKDIR": seq.workdir, "ATLAS_ACTION": step["action"], "ATLAS_DEPLOY": " ".join(deploy),
            **platform.solve_config(seq), **({"ODYSSEY_AGENT_RESET": 1} if agent_reset else {})},
            platform.template_dirs)

    # The hashes of the step tokens, for the platform's reset controller only.
    tokens_file = env_dir / platform.tokens_file
    tokens_file.parent.mkdir(exist_ok=True)
    tokens_file.write_text(json.dumps({"version": 1, "tokens": tokens}, indent=1) + "\n")
    (task_dir / ocompile.MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    (task_dir / "task.toml").write_text(task_toml(atlas, steps, manifest))
    return task_dir


def _q(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def task_toml(atlas: Atlas, steps: list[dict], manifest: dict) -> str:
    seq, env = atlas.seq, atlas.seq.environment
    description = f"SWE-Odyssey {seq.id}, arm {manifest['arm']}, ordering {manifest['ordering_id']}"
    lines = [
        "# Generated by scripts/atlas/compile_atlas.py; edit the sequence and recompile instead.",
        'schema_version = "1.4"',
        'multi_step_reward_strategy = "mean"',
        "",
        "[task]",
        f"name = {_q(manifest['task_name'])}",
        f"description = {_q(description)}",
        f"keywords = {json.dumps(['swe-odyssey', seq.id, manifest['arm']])}",
        "",
        "[metadata]",
        f"odyssey_sequence = {_q(seq.id)}",
        f"odyssey_arm = {_q(manifest['arm'])}",
        f"odyssey_ordering_id = {_q(manifest['ordering_id'])}",
        f"odyssey_ordering = {json.dumps(manifest['ordering'])}",
        f"odyssey_manifest = {_q(json.dumps(manifest, sort_keys=True))}",
        "",
        "[agent]",
        f"timeout_sec = {seq.agent_timeout_sec!r}",
        "",
        "[verifier]",
        f"timeout_sec = {seq.verifier_timeout_sec!r}",
        "",
        "[environment]",
        f"workdir = {_q(seq.workdir)}",
        f"network_mode = {_q('public' if env.allow_internet else 'no-network')}",
    ]
    if env.build_timeout_sec is not None:
        lines.append(f"build_timeout_sec = {env.build_timeout_sec!r}")
    for key in ("cpus", "memory_mb", "storage_mb"):
        value = getattr(env, key)
        if value is not None:
            lines.append(f"{key} = {value}")
    for step in steps:
        at = atlas.tickets[step["ticket"]]
        # Harbor 0.22 multi_step.py: a step's [steps.agent] timeout_sec overrides [agent], and its
        # [steps.verifier] timeout_sec (default 600) is always used for the step's verifier.
        lines += ["", "[[steps]]", f"name = {_q(step['name'])}", "",
                  "[steps.agent]", f"timeout_sec = {at.agent_timeout!r}", "",
                  "[steps.verifier]", f"timeout_sec = {at.verifier_timeout!r}"]
    text = "\n".join(lines) + "\n"
    tomllib.loads(text)
    return text


def ordering_manifest(atlas: Atlas, ordering: odesign.Ordering, framing: str, offline: bool) -> dict:
    arm = ocompile.ArmOptions(code_state="forward-merge", framing=framing, feedback="none")
    manifest = ocompile.build_manifest(atlas.seq, ordering, arm)
    arm_id = arm_label(framing, offline)
    manifest["arm"] = arm_id
    manifest["arm_options"]["code_state"] = CODE_STATE
    if offline:
        manifest["arm_options"]["network"] = "offline"
    manifest["task_name"] = f"odyssey/{atlas.seq.id}__{arm_id}__{ordering.id}"
    manifest["generator"] = "scripts/atlas/compile_atlas.py"
    return manifest


def arm_label(framing: str, offline: bool) -> str:
    return f"{CODE_STATE_SHORT}-{FRAMING_SHORT[framing]}-nofb" + ("-offline" if offline else "")


def compile_ordering(atlas: Atlas, ordering: odesign.Ordering, out_root: Path, *, framing: str = "informed",
                     offline: bool = False, guard: bool = True, hints: bool = False,
                     agent_clis: tuple[str, ...] = ()) -> Path:
    if len(set(ordering.tickets)) != len(ordering.tickets):
        raise SystemExit(f"ordering {ordering.id} repeats a ticket")
    for tid in ordering.tickets:
        if tid not in atlas.tickets:
            raise SystemExit(f"unknown ticket {tid}; known: {', '.join(atlas.tickets)}")
    if atlas.chain:
        steps = chain_plan(atlas, list(ordering.tickets))
        arm_id = arm_label(framing, offline) + ("-hints" if hints else "")
        manifest = chain_manifest(atlas, steps, arm=arm_id, ordering_id=ordering.id, design=ordering.design,
                                  framing=framing, offline=offline, hints=hints)
    else:
        if hints:
            raise SystemExit("--hints is for chain sequences (tickets with hints.md)")
        manifest = ordering_manifest(atlas, ordering, framing, offline)
        steps = ordering_plan(atlas, ordering)
    if not guard:
        manifest["arm"] += "-noguard"
        manifest["arm_options"]["guard"] = "disabled (experiment)"
        manifest["task_name"] = f"odyssey/{atlas.seq.id}__{manifest['arm']}__{ordering.id}"
    name = f"{atlas.seq.id}__{manifest['arm']}__{ordering.id}"
    return write_task(atlas, steps, out_root=out_root, task_dir_name=name, manifest=manifest, offline=offline,
                      guard=guard, hints=hints, agent_clis=agent_clis)


def chain_manifest(atlas: Atlas, steps: list[dict], *, arm: str, ordering_id: str, design: str, framing: str,
                   offline: bool, hints: bool, action: str = "reference") -> dict:
    """odyssey.json for a chain task, with the keys `odyssey account` reads (as ocompile.build_manifest)."""
    seq = atlas.seq
    options = {"code_state": CODE_STATE, "framing": framing, "feedback": "none", "chain": True}
    if offline:
        options["network"] = "offline"
    if hints:
        options["hints"] = True
    if action != "reference":
        options["oracle_action"] = action
    return {
        "odyssey_manifest_version": 1,
        "sequence": seq.id,
        "task_name": f"odyssey/{seq.id}__{arm}__{ordering_id}",
        "arm": arm,
        "arm_options": options,
        "ordering_id": ordering_id,
        "design": design,
        "ordering": [s["ticket"] for s in steps],
        "workdir": seq.workdir,
        "memory_dir": seq.memory_dir,
        "repo_memory_files": list(seq.repo_memory_files),
        "generator": "scripts/atlas/compile_atlas.py",
        "steps": [{"name": s["name"], "position": s["position"], "ticket": s["ticket"],
                   "title": atlas.tickets[s["ticket"]].ticket.title,
                   "cluster": atlas.tickets[s["ticket"]].ticket.cluster,
                   "role": atlas.tickets[s["ticket"]].ticket.role,
                   "state_tickets": list(s["state_tickets"]),
                   "chain_position": s["chain_position"], "chain_length": s["chain_length"]} for s in steps],
    }


def paired_label(offline: bool = False, hints: bool = False) -> str:
    return PAIRED + ("-hints" if hints else "") + ("-offline" if offline else "")


def compile_paired(atlas: Atlas, out_root: Path, *, framing: str = "informed", offline: bool = False,
                   hints: bool = False, agent_clis: tuple[str, ...] = ()) -> list[Path]:
    """The paired protocol for a chain of N tickets, as N + 1 tasks.

    <seq>__paired__exp          the whole chain in one task: the experienced arm (run it with
                                --resume-trajectory, so one session carries across the tickets)
    <seq>__paired__fresh-<ID>   one task per ticket, whose setup builds that ticket's start state
                                (the base plus the references before it, redeployed): the fresh arm.
                                A new trial has new containers, so the agent's home, /tmp, the
                                memory directory and the repository memory files start empty.

    Ticket k therefore starts from the same state in both arms and gets the same instruction
    (the header says "ticket k of N" in both); the arms differ only in the agent's history.
    """
    if not atlas.chain:
        raise SystemExit(f"--design {PAIRED} needs a chain sequence (chain = true in sequence.toml); "
                         f"{atlas.seq.id} is not one")
    arm = paired_label(offline, hints)
    order = atlas.order
    plans = [("exp", chain_plan(atlas, order))] + [(f"fresh-{tid}", chain_plan(atlas, [tid])) for tid in order]
    out = []
    for ordering_id, steps in plans:
        manifest = chain_manifest(atlas, steps, arm=arm, ordering_id=ordering_id, design=PAIRED, framing=framing,
                                  offline=offline, hints=hints)
        manifest["arm_options"]["paired_arm"] = "experienced" if ordering_id == "exp" else "fresh"
        out.append(write_task(atlas, steps, out_root=out_root, task_dir_name=f"{atlas.seq.id}__{arm}__{ordering_id}",
                              manifest=manifest, offline=offline, hints=hints, agent_clis=agent_clis))
    return out


def compile_validation(atlas: Atlas, tid: str, out_root: Path, *, subset_k: int | None, seed: int,
                       repeat_reference: int, offline: bool, others: list[str] | None = None,
                       agent_reset: bool = False) -> Path:
    steps = validation_plan(atlas, tid, subset_k=subset_k, seed=seed, repeat_reference=repeat_reference,
                            others=others)
    digest = hashlib.sha1(json.dumps([(s["state_tickets"], s["action"]) for s in steps]).encode()).hexdigest()[:6]
    ordering_id = f"v-{tid.lower()}-{digest}"
    arm_id = "validate" + ("-offline" if offline else "") + ("-agentreset" if agent_reset else "")
    at = atlas.tickets[tid]
    manifest = {
        "odyssey_manifest_version": 1,
        "sequence": atlas.seq.id,
        "task_name": f"odyssey/{atlas.seq.id}__{arm_id}__{ordering_id}",
        "arm": arm_id,
        "arm_options": {"code_state": CODE_STATE, "framing": "natural", "purpose": "validation"},
        "ordering_id": ordering_id,
        "design": "validation",
        "ordering": [s["ticket"] for s in steps],
        "workdir": atlas.seq.workdir,
        "memory_dir": atlas.seq.memory_dir,
        "repo_memory_files": list(atlas.seq.repo_memory_files),
        "generator": "scripts/atlas/compile_atlas.py validate-plan",
        "validation": {"ticket": tid, "grading": at.full_grading, "subset_sample": subset_k, "seed": seed,
                       "agent_reset": agent_reset},
        "steps": [{**s, "title": at.ticket.title, "cluster": at.ticket.cluster, "role": at.ticket.role}
                  for s in steps],
    }
    name = f"{atlas.seq.id}__{arm_id}__{ordering_id}"
    return write_task(atlas, steps, out_root=out_root, task_dir_name=name, manifest=manifest, offline=offline,
                      agent_reset=agent_reset)


# --- agent harnesses baked into the image ---------------------------------------------------------

# --agent-cli: harnesses installed into the agent image at build time, pinned, so that a trial does
# not download its agent when it starts (same blocks and versions as `odyssey compile --agent-cli`).
#   claude-code   Claude Code and Codex (odyssey/templates/egress/Dockerfile.agent-cli)
#   kimi-cli      kimi-cli under /root/.local/bin (Dockerfile.uv-tools; harbor_agents:KimiCliPreinstalled)
AGENT_CLIS = ("claude-code", "kimi-cli")


def add_agent_clis(env_dir: Path, names: tuple[str, ...]) -> None:
    """Append the install blocks to the environment's Dockerfile (its last stage is the agent image)."""
    unknown = sorted(set(names) - set(AGENT_CLIS))
    if unknown:
        raise SystemExit(f"--agent-cli must be one of {', '.join(AGENT_CLIS)}, got {', '.join(unknown)}")
    dockerfile = env_dir / "Dockerfile"
    text = dockerfile.read_text()
    last = [line for line in text.splitlines() if line.startswith("FROM ")][-1]
    if not last.rstrip().endswith(" AS agent"):
        raise SystemExit(f"{dockerfile}: the last stage must be the agent image, found {last!r}")
    if not text.endswith("\n"):
        text += "\n"
    # The Claude Code block also brings the private Node.js the other blocks may use.
    text += ocompile.egress_dockerfile_block()
    if "kimi-cli" in names:
        text += ocompile.agent_cli_extras_block(("kimi-cli",))
    dockerfile.write_text(text)


# --- CLI ----------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("sequence", type=Path)
        p.add_argument("--extra-tickets", type=Path, action="append", default=[],
                       help="directory of extra ticket dirs (each with ticket.toml), e.g. testing/tickets")

    c = sub.add_parser("compile", help="ordering(s) x one arm -> task dirs")
    common(c)
    c.add_argument("--out", type=Path, required=True)
    group = c.add_mutually_exclusive_group(required=True)
    group.add_argument("--ordering", help="comma-separated ticket ids")
    group.add_argument("--design", choices=(*odesign.DESIGNS, PAIRED),
                       help=f"{PAIRED}: chain sequences only (one experienced task + one fresh task per ticket)")
    c.add_argument("--n", type=int)
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--framing", choices=sorted(FRAMING_SHORT), default="informed")
    c.add_argument("--offline", action="store_true",
                   help="agent_net internal (no internet for main): proves setup and graders need none")
    c.add_argument("--unsafe-no-guard", action="store_true",
                   help="EXPERIMENT ONLY: main runs without the PID-1 guard (shows the forgery it prevents)")
    c.add_argument("--agent-cli", action="append", default=[], choices=AGENT_CLIS, dest="agent_clis",
                   help="bake a harness into the agent image (repeatable): claude-code (with codex), kimi-cli")
    c.add_argument("--hints", action="store_true",
                   help="ticket QA only (the hint test that accepts or rejects a ticket), never a benchmark run: "
                        "append each ticket's hints.md to its instruction (chain sequences)")

    v = sub.add_parser("validate-plan", help="one ticket's validation conditions as one task")
    common(v)
    v.add_argument("ticket")
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("--subset-sample", type=int, default=None, help="K subsets of the other tickets (default: all)")
    v.add_argument("--seed", type=int, default=0)
    v.add_argument("--repeat-reference", type=int, default=1)
    v.add_argument("--others", help="comma-separated other tickets to draw subsets from (default: all)")
    v.add_argument("--offline", action="store_true")
    v.add_argument("--agent-reset", action="store_true",
                   help="each step's oracle first calls odyssey-reset and redeploys, as an agent would mid-turn")

    k = sub.add_parser("check", help="static checks of the ticket directories")
    common(k)

    args = parser.parse_args(argv)
    atlas = load(args.sequence, args.extra_tickets)
    if args.cmd == "check":
        print(f"{len(atlas.tickets)} ticket(s) OK: {', '.join(atlas.tickets)}")
        return 0
    if args.cmd == "validate-plan":
        others = [t for t in args.others.split(",") if t] if args.others else None
        path = compile_validation(atlas, args.ticket, args.out, subset_k=args.subset_sample, seed=args.seed,
                                  repeat_reference=args.repeat_reference, offline=args.offline, others=others,
                                  agent_reset=args.agent_reset)
        print(path)
        return 0
    if args.design == PAIRED:
        for path in compile_paired(atlas, args.out, framing=args.framing, offline=args.offline, hints=args.hints,
                                   agent_clis=tuple(args.agent_clis)):
            print(path)
        return 0
    if args.ordering:
        orderings = [odesign.explicit([t.strip() for t in args.ordering.split(",") if t.strip()])]
    elif atlas.chain:
        raise SystemExit(
            f"{atlas.seq.id} is a chain sequence: its tickets build on each other in a fixed order, so the "
            f"rotation designs ({', '.join(odesign.DESIGNS)}) do not apply. Use --design {PAIRED}, or --ordering "
            f"with the chain from its first ticket or one ticket alone.")
    else:
        orderings = odesign.generate(args.design, list(atlas.tickets), n=args.n, seed=args.seed)
    for ordering in orderings:
        print(compile_ordering(atlas, ordering, args.out, framing=args.framing, offline=args.offline,
                               guard=not args.unsafe_no_guard, hints=args.hints,
                               agent_clis=tuple(args.agent_clis)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
