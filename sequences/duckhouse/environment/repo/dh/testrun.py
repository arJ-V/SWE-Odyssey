"""`dh test`: the project's tests without building models, chosen by what you are changing (ADR 0014).

    dh test                          every data test and unit test (dbt test), then the house tests' failures
    dh test --unit                   unit tests only (`unit_tests:` in the models' YAML)
    dh test --data                   data tests only (generic and singular; failures stored in `audit`)
    dh test --model NAME [NAME ...]  the tests of these models
    dh test --model NAME --children  ... and of the models that read them directly
    dh test --changed                the tests of every model the working tree changed (git), and of their
                                     direct readers: what a change must keep green before it ships
    dh test --tools                  the dh package's own tests (tests/dh; no warehouse, no network)
    dh test --list [selection]       what would run, without running it
    dh test ... -- <dbt arguments>   anything after `--` goes to dbt as it is

Tests run against the warehouse as it is: a unit test reads its inputs' column types from the built
relations, a data test reads the built model. Build what you changed first (`bin/dh build --select ...`),
or use `bin/dh build`, which runs every test in the order of the models.

`--changed` maps files to models: a model's SQL is that model; a YAML file is every model, source and unit
test it declares; a macro is every model that calls it; a seed is the seed. The models that read them
directly come too (`<model>+1`), since a change to a shared model is where its readers break (ADR 0014).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

from . import REPO, dbt, report, work
from . import graph as g


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dh test", description="Run the project's tests (data and unit).")
    kind = p.add_mutually_exclusive_group()
    kind.add_argument("--unit", action="store_true", help="unit tests only")
    kind.add_argument("--data", action="store_true", help="data tests only")
    kind.add_argument("--tools", action="store_true", help="the dh package's own tests (tests/dh)")
    p.add_argument("--model", nargs="+", default=[], help="the tests of these models")
    p.add_argument("--children", action="store_true", help="also the tests of the models that read them directly")
    p.add_argument("--changed", action="store_true", help="the tests of the models the working tree changed")
    p.add_argument("--list", action="store_true", help="say what would run; run nothing")
    return p


def changed_files(repo: Path = REPO) -> list[str]:
    """Files the working tree changed against HEAD, untracked ones included (paths relative to the repo)."""
    done = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "--", "."], cwd=repo,
                          capture_output=True, text=True)
    if done.returncode != 0:
        said = (done.stderr.strip().splitlines() or ["git status failed"])[0]
        raise g.Missing(f"git cannot list the changes ({said}); give --model instead of --changed")
    top = subprocess.run(["git", "rev-parse", "--show-prefix"], cwd=repo, capture_output=True, text=True).stdout.strip()
    out = []
    for line in done.stdout.splitlines():
        path = line[3:].split(" -> ")[-1].strip().strip('"')
        if top and path.startswith(top):
            path = path[len(top):]
        out.append(path)
    return sorted(set(out))


def yaml_names(path: Path) -> set[str]:
    """Models, unit tests' models and sources (as <source>.<table>) a YAML file declares."""
    try:
        doc = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return set()
    if not isinstance(doc, dict):
        return set()
    names = {m.get("name") for m in doc.get("models", []) or [] if isinstance(m, dict)}
    names |= {u.get("model") for u in doc.get("unit_tests", []) or [] if isinstance(u, dict)}
    for source in doc.get("sources", []) or []:
        for table in source.get("tables", []) or []:
            names.add(f"{source.get('name')}.{table.get('name')}")
    return {n for n in names if n}


def models_for(gr: g.Graph, files: list[str]) -> tuple[list[str], list[str]]:
    """(the model and seed names the files change, the files that map to none)."""
    names: set[str] = set()
    unmapped = []
    by_path = {gr.path(uid): uid for uid in gr.nodes if gr.kind(uid) in ("model", "seed")}
    macro_files: dict[str, set[str]] = {}
    for uid, macro in (gr.manifest.get("macros") or {}).items():
        macro_files.setdefault(macro.get("original_file_path", ""), set()).add(uid)
    for path in files:
        if path in by_path:
            names.add(gr.name(by_path[path]))
        elif path.startswith("models/") and path.endswith((".yml", ".yaml")):
            for name in yaml_names(gr.repo / path):
                if "." in name:
                    try:
                        source = gr.find(name)
                    except g.Missing:
                        continue
                    names |= {gr.name(c) for c in gr.children(source) if gr.kind(c) == "model"}
                else:
                    names.add(name)
        elif path in macro_files:
            wanted = macro_files[path]
            names |= {gr.name(uid) for uid in gr.models()
                      if wanted & set((gr.nodes[uid].get("depends_on") or {}).get("macros", []))}
        elif path.startswith("seeds/") and path.endswith(".csv"):
            names.add(Path(path).stem)
        elif path.startswith(("models/", "macros/", "seeds/", "tests/")):
            unmapped.append(path)
    return sorted(names), unmapped


def selection(models: list[str], children: bool, unit: bool, data: bool) -> list[str]:
    """dbt --select arguments for the tests of `models` (all tests when none)."""
    suffix = ",test_type:unit" if unit else ",test_type:data" if data else ""
    if not models:
        return ["--select", suffix.lstrip(",")] if suffix else []
    return ["--select", *[f"{m}{'+1' if children else ''}{suffix}" for m in models]]


def unit_failures() -> list[str]:
    target = work() / "target"
    try:
        results = json.loads((target / "run_results.json").read_text())["results"]
    except (OSError, KeyError, ValueError):
        return []
    out = []
    for r in results:
        uid = r.get("unique_id", "")
        if uid.startswith("unit_test.") and r.get("status") in ("fail", "error"):
            parts = uid.split(".")
            message = (r.get("message") or "").strip().splitlines()
            out.append(f"FAIL unit {parts[-2]}::{parts[-1]}" + (f": {message[0][:160]}" if message else ""))
    return sorted(out)


def tools() -> int:
    """tests/dh with this interpreter (unittest, so the toolchain needs nothing more; pytest runs them too)."""
    command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests/dh", "-p", "test_*.py"]
    return subprocess.run(command, cwd=REPO).returncode


def main(argv: list[str]) -> int:
    if "--" in argv:
        at = argv.index("--")
        ours, passthrough = argv[:at], argv[at + 1:]
    else:
        ours, passthrough = argv, []
    args = parser().parse_args(ours)
    if args.tools:
        return tools()
    models = list(args.model)
    if args.changed:
        try:
            gr = g.load()
            files = changed_files()
        except g.Missing as exc:
            print(f"dh test: {exc}")
            return 1
        found, unmapped = models_for(gr, files)
        for path in unmapped:
            print(f"dh test: {path} changes no model's tests directly; it is run with everything (bin/dh test)")
        if not found:
            print("dh test: the working tree changes no model" + (" (with tests)" if files else ""))
            return 0
        print(f"dh test: changed: {', '.join(found)}")
        models += found
    select = selection(sorted(set(models)), args.children or args.changed, args.unit, args.data)
    if args.list:
        return dbt("ls", "--resource-type", "test", "--resource-type", "unit_test", *select, *passthrough)
    code = dbt("test", *select, *passthrough)
    lines = report.house_failures() + unit_failures()
    if lines:
        print()
        for line in lines:
            print(line)
    return code
