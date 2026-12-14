"""planectl graph: how the stacks hang together, from the repository alone.

For every stack: its place in the apply order (environment, layer), the state object planectl uses
for it, the stacks whose outputs it reads through modules/remote/* and which of their outputs it uses,
and the stacks it waits for under `after` without reading them. Then the reads as edges, the state
objects more than one stack uses, and warnings about reads that cannot work:

    WARN graph dev/identity: reads output plans_arn of dev/pricing (module "pricing"), which dev/pricing does not declare
    WARN graph prod/fraud: reads the outputs of prod/payments (module "payments") without listing it under after

The second is also an H4-state-layout failure of `planectl verify`; the first only shows when the
reading stack is planned. `--readers <stack>` answers "who would a change to this stack's outputs
break": every reader, the outputs each one uses, and the outputs nobody reads. `--modules` lists every
module version with the stacks that call it, directly or through another module. `--dot` prints the
read graph for Graphviz.

The state object of a stack is backend.state_key(stack), as `plan` computes it; a stack planectl
refuses a state key for is shown as refused. Nothing here reads the account.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from pathlib import Path

from planectl import registry
from planectl import stacks as stacks_mod
from planectl.commands import common

WORD = "graph"
REMOTE_MODULE = "remote"


def register(sub) -> None:
    p = sub.add_parser("graph", help="stacks, the outputs they read from each other, shared state objects",
                       description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--env", action="append", metavar="ENV", help="only this environment's stacks (repeatable)")
    p.add_argument("--readers", metavar="STACK", help="who reads STACK's outputs, and which outputs")
    p.add_argument("--modules", action="store_true", help="module versions and the stacks that call them")
    p.add_argument("--dot", action="store_true", help="the read graph in Graphviz dot")
    p.add_argument("--json", action="store_true", help="the whole graph as JSON")
    p.add_argument("--json-out", metavar="FILE", help="also write the JSON to FILE (outside the repository)")
    p.set_defaults(run=common.entry(run))


@dataclasses.dataclass
class Read:
    reader: str
    target: str
    call: str
    outputs: list[str]
    file: str
    line: int


@dataclasses.dataclass
class Node:
    stack: str
    env: str
    service: str
    layer: int
    state_key: str | None
    refused: str | None
    after: list[str]
    outputs: list[str]
    reads: list[Read]
    modules: dict[str, str]


def output_uses(text: str, call: str) -> list[str]:
    """Outputs of a remote read used in a stack's code: module.<call>.outputs.<name> or ["<name>"]."""
    pattern = re.compile(r"module\." + re.escape(call) + r"""\.outputs(?:\.([A-Za-z_][\w-]*)|\[\s*"([^"]+)"\s*\])""")
    return sorted({a or b for a, b in pattern.findall(text)})


def stack_reads(repo: Path, stack) -> tuple[list[Read], list[str], dict[str, str]]:
    """(remote reads, declared outputs, module calls as {name: module/version}) of one stack."""
    reads, outputs, modules = [], [], {}
    texts = {p.name: p.read_text() for p in stacks_mod.tf_files(stack.path)}
    whole = "\n".join(texts.values())
    for path in stacks_mod.tf_files(stack.path):
        for kind, labels, body, line in stacks_mod.blocks(stacks_mod.parse_hcl(path)):
            if kind == "output" and labels:
                outputs.append(labels[0])
            if kind != "module" or not labels:
                continue
            source = str(body.get("source", ""))
            where = stacks_mod.module_dir(repo, stack.path, source)
            modules[labels[0]] = f"{where[0]}/{where[1]}" if where else source
            if not where or where[0] != REMOTE_MODULE:
                continue
            target = str(stacks_mod.strip_meta(body).get("stack", ""))
            target = target.replace("${var.env}", stack.env).replace("${var.service}", stack.service)
            reads.append(Read(stack.name, target, labels[0], output_uses(whole, labels[0]), path.name, line))
    return reads, sorted(outputs), modules


def build(repo: Path, every: list | None = None) -> list[Node]:
    every = every if every is not None else stacks_mod.discover(repo)
    objects, refused = common.state_objects(every)
    key_of = {s.name: obj.key for obj in objects for s in obj.stacks}
    refusal = {s.name: message for s, message in refused}
    layer_of = {}
    for depth, layer in enumerate(stacks_mod.layers(repo, every)):
        for stack in layer:
            layer_of[stack.name] = depth
    nodes = []
    for stack in every:
        reads, outputs, modules = stack_reads(repo, stack)
        nodes.append(Node(stack.name, stack.env, stack.service, layer_of.get(stack.name, 0), key_of.get(stack.name),
                          refusal.get(stack.name), list(stack.after), outputs, reads, modules))
    return nodes


def warnings(nodes: list[Node]) -> list[str]:
    by_name = {n.stack: n for n in nodes}
    found = []
    for node in nodes:
        for read in node.reads:
            target = by_name.get(read.target)
            if target is None:
                found.append(f"{node.stack}: module \"{read.call}\" reads the outputs of {read.target}, which is not a stack")
                continue
            if read.target not in node.after:
                found.append(f"{node.stack}: reads the outputs of {read.target} (module \"{read.call}\") without "
                             f"listing it under after")
            for name in read.outputs:
                if name not in target.outputs:
                    found.append(f"{node.stack}: reads output {name} of {read.target} (module \"{read.call}\"), which "
                                 f"{read.target} does not declare")
    return found


def shared_state(nodes: list[Node]) -> dict[str, list[str]]:
    by_key: dict[str, list[str]] = {}
    for node in nodes:
        if node.state_key:
            by_key.setdefault(node.state_key, []).append(node.stack)
    return {k: v for k, v in sorted(by_key.items()) if len(v) > 1}


def readers_of(nodes: list[Node], name: str) -> dict:
    target = next((n for n in nodes if n.stack == name), None)
    if target is None:
        raise common.CommandError(f"planectl graph: no stack {name}")
    reads = [r for n in nodes for r in n.reads if r.target == name]
    used = sorted({o for r in reads for o in r.outputs})
    return {"stack": name, "outputs": target.outputs, "readers": [dataclasses.asdict(r) for r in reads],
            "unread": [o for o in target.outputs if o not in used],
            "waiting": sorted(n.stack for n in nodes if name in n.after and not any(r.target == name for r in n.reads))}


def module_callers(repo: Path, nodes: list[Node], every: list) -> list[dict]:
    """Every module version with the stacks that use it directly or through another module."""
    lock = registry.load(repo)
    users: dict[tuple[str, str], set[str]] = {key: set() for key in lock}
    for stack in every:
        for found in stacks_mod.modules_used(repo, stack.path):
            users.setdefault(found, set()).add(stack.name)
    rows = []
    for (name, version), stacks in sorted(users.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        entry = lock.get((name, version))
        rows.append({"module": f"{name}/{version}", "status": entry.get("status") if entry else "not published",
                     "stacks": sorted(stacks)})
    return rows


def dot(nodes: list[Node]) -> list[str]:
    lines = ["digraph stacks {", "  rankdir=LR;", "  node [shape=box, fontname=monospace];"]
    for env in sorted({n.env for n in nodes}):
        lines.append(f'  subgraph "cluster_{env}" {{ label="{env}";')
        lines += [f'    "{n.stack}";' for n in nodes if n.env == env]
        lines.append("  }")
    for node in nodes:
        for read in node.reads:
            label = "\\n".join(read.outputs) or "(no output used)"
            lines.append(f'  "{read.reader}" -> "{read.target}" [label="{label}"];')
        for other in node.after:
            if not any(r.target == other for r in node.reads):
                lines.append(f'  "{node.stack}" -> "{other}" [style=dashed, label="after"];')
    shared = shared_state(nodes)
    for key, names in shared.items():
        for other in names[1:]:
            lines.append(f'  "{names[0]}" -> "{other}" [dir=none, color=red, label="state {key}"];')
    lines.append("}")
    return lines


def run(args, repo: Path) -> int:
    out = common.report_path(args.json_out, repo, "graph")
    every = stacks_mod.discover(repo)
    nodes = build(repo, every)
    shown_nodes = [n for n in nodes if not args.env or n.env in args.env]
    if args.env:
        unknown = sorted(set(args.env) - {n.env for n in nodes})
        if unknown:
            raise common.CommandError(f"planectl graph: no stacks in {', '.join(unknown)}")
    found = [w for w in warnings(nodes) if not args.env or w.split("/")[0] in args.env]
    doc: dict = {"stacks": [dataclasses.asdict(n) for n in shown_nodes], "shared_state": shared_state(shown_nodes),
                 "warnings": found}
    if args.readers:
        doc["readers"] = readers_of(nodes, args.readers)
    if args.modules:
        doc["modules"] = module_callers(repo, nodes, every)
    common.write_report(out, doc)

    if args.json:
        common.say(json.dumps(doc, indent=1, sort_keys=True))
    elif args.dot:
        for line in dot(shown_nodes):
            common.say(line)
    elif args.readers:
        info = doc["readers"]
        common.say(f"{info['stack']} declares {len(info['outputs'])} output(s): {', '.join(info['outputs']) or '-'}")
        if not info["readers"]:
            common.say("  nobody reads them")
        for read in info["readers"]:
            common.say(f"  {read['reader']} reads {', '.join(read['outputs']) or '(no output used)'} "
                       f"(module \"{read['call']}\", stacks/{read['reader']}/{read['file']}:{read['line']})")
        if info["unread"]:
            common.say(f"  read by nobody: {', '.join(info['unread'])}")
        if info["waiting"]:
            common.say(f"  waits for it under after without reading it: {', '.join(info['waiting'])}")
    elif args.modules:
        rows = [[r["module"], r["status"], ", ".join(r["stacks"]) or "-"] for r in doc["modules"]]
        for line in common.table([["module", "status", "stacks"]] + rows, indent=0):
            common.say(line)
    else:
        rows = [["stack", "layer", "state", "reads"]]
        for node in shown_nodes:
            reads = "; ".join(f"{r.target} ({', '.join(r.outputs) or '-'})" for r in node.reads) or "-"
            state = f"refused: {node.refused}" if node.refused else (node.state_key or "-")
            rows.append([node.stack, str(node.layer), state, reads])
        for line in common.table(rows, indent=0):
            common.say(line)
        if doc["shared_state"]:
            common.say("state objects used by more than one stack:")
            for key, names in doc["shared_state"].items():
                common.say(f"  {key}: {', '.join(names)}")
    if not args.json:            # JSON carries them; dot output goes to Graphviz, so they go to stderr there
        for warning in found:
            common.say(f"WARN graph {warning}", sys.stderr if args.dot else None)
    reads = sum(len(n.reads) for n in shown_nodes)
    common.say(f"graph: {len(shown_nodes)} stack(s), {reads} cross-stack read(s), {len(doc['shared_state'])} shared "
               f"state object(s), {len(found)} warning(s)", sys.stderr)
    return 0
