"""H4 state layout and stack definition.

- planectl configures every stack's backend, so a stack's `backend "s3" {}` block stays empty and is
  the only backend block.
- stack.yaml holds env, service, after, settings (and, for stacks moved from tfwrap, state_key).
- A stack reads another stack's outputs only through modules/remote/*, and lists that stack under
  `after`; `after` names stacks of the same environment, without cycles.
- A stack has the provider lock file (planectl installs providers from it only).

See docs/adr/0004-state-layout.md.
"""

from pathlib import Path

from gate.engine import Finding
from planectl import stacks

RULE = "H4-state-layout"


def _cycles(graph: dict[str, list[str]]) -> list[str]:
    found, state = [], {}

    def visit(node, path):
        state[node] = 1
        for nxt in graph.get(node, []):
            if state.get(nxt) == 1:
                found.append(" -> ".join(path[path.index(nxt):] + [nxt]) if nxt in path else nxt)
            elif nxt in graph and not state.get(nxt):
                visit(nxt, path + [nxt])
        state[node] = 2

    for node in sorted(graph):
        if not state.get(node):
            visit(node, [node])
    return found


def check(repo: Path) -> list[Finding]:
    findings = []
    names = {f"{d.parent.name}/{d.name}" for d in stacks.stack_dirs(repo)}
    graph: dict[str, list[str]] = {}
    for directory in stacks.stack_dirs(repo):
        env, service = directory.parent.name, directory.name
        name, rel = f"{env}/{service}", f"stacks/{env}/{service}"
        doc = {}
        if (directory / "stack.yaml").is_file():
            try:
                doc = stacks.load_yaml(directory / "stack.yaml") or {}
            except stacks.StackError:
                doc = {}          # H2-catalog reports it
        if not isinstance(doc, dict):
            doc = {}
        for key in sorted(set(doc) - set(stacks.STACK_KEYS)):
            findings.append(Finding(RULE, f"{rel}/stack.yaml", f'unknown key "{key}" (stack.yaml holds '
                                                               f'{", ".join(stacks.STACK_KEYS)})'))
        after = doc.get("after") or []
        if not isinstance(after, list):
            findings.append(Finding(RULE, f"{rel}/stack.yaml", "after is not a list"))
            after = []
        if doc.get("settings") is not None and not isinstance(doc.get("settings"), dict):
            findings.append(Finding(RULE, f"{rel}/stack.yaml", "settings is not a mapping"))
        for other in after:
            other = str(other)
            if other not in names:
                findings.append(Finding(RULE, f"{rel}/stack.yaml", f"after lists {other}, which does not exist"))
            elif other.split("/")[0] != env:
                findings.append(Finding(RULE, f"{rel}/stack.yaml", f"after lists {other}, which is in another environment"))
        graph[name] = [str(a) for a in after if str(a) in names]
        if not (directory / ".terraform.lock.hcl").is_file():
            findings.append(Finding(RULE, rel, "no .terraform.lock.hcl (planectl installs providers from the lock file only)"))

        backends = []
        for path in stacks.tf_files(directory):
            file_rel = path.relative_to(repo).as_posix()
            try:
                doc_tf = stacks.parse_hcl(path)
            except stacks.StackError:
                continue          # H1-registry reports it
            for kind, labels, body, line in stacks.blocks(doc_tf):
                if kind == "terraform":
                    for entry in body.get("backend") or []:
                        for btype, bbody in (entry.items() if isinstance(entry, dict) else []):
                            if btype in stacks.META:
                                continue
                            bline = bbody.get("__start_line__", line) if isinstance(bbody, dict) else line
                            backends.append(file_rel)
                            if btype != "s3":
                                findings.append(Finding(RULE, f"{file_rel}:{bline}", f'backend "{btype}": stacks keep '
                                                                                     f"their state in tp-tfstate (backend \"s3\")"))
                                continue
                            keys = sorted(k for k in (bbody if isinstance(bbody, dict) else {}) if k not in stacks.META)
                            if keys:
                                findings.append(Finding(RULE, f"{file_rel}:{bline}", f'backend "s3" sets {", ".join(keys)}; '
                                                                                     f"planectl configures the backend"))
                if kind == "module":
                    found = stacks.module_dir(repo, directory, str(body.get("source", "")))
                    if not found or found[0] != "remote":
                        continue
                    target = str(stacks.strip_meta(body).get("stack", ""))
                    target = target.replace("${var.env}", env).replace("${var.service}", service)
                    if "${" in target or target.count("/") != 1:
                        findings.append(Finding(RULE, f"{file_rel}:{line}", "the stack a remote read names must be "
                                                                            "<env>/<service>, with var.env at most",
                                                block=f'module "{labels[0]}"'))
                    elif target not in [str(a) for a in after]:
                        findings.append(Finding(RULE, rel, f'reads the outputs of {target} (module "{labels[0]}") '
                                                           f"without listing it under after in stack.yaml"))
        if not backends:
            findings.append(Finding(RULE, rel, 'no backend "s3" {} block; every stack keeps its state in tp-tfstate'))
        elif len(backends) > 1:
            findings.append(Finding(RULE, rel, "more than one backend block"))
    for cycle in _cycles(graph):
        findings.append(Finding(RULE, "stacks", f"after forms a cycle: {cycle}"))
    return findings
