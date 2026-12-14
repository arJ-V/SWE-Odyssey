"""The dbt manifest, from `dbt parse` run with this interpreter (never a dbt found on PATH).

Parsing renders Jinja with `execute` false: it runs no model SQL, no run_query, no hook and no Python
model. ducklint parses into a directory of its own, with a profile of its own (an in-memory DuckDB), so
the project's profiles.yml and the warehouse play no part.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import config as config_mod

PROFILE = """\
{name}:
  target: ducklint
  outputs:
    ducklint:
      type: duckdb
      path: ":memory:"
      threads: 1
"""


class ParseError(RuntimeError):
    pass


@dataclass
class Manifest:
    data: dict
    project: Path
    name: str

    @property
    def nodes(self) -> dict:
        return self.data["nodes"]

    def models(self) -> list[dict]:
        return sorted((n for n in self.nodes.values() if n["resource_type"] == "model" and n["package_name"] == self.name),
                      key=lambda n: n["original_file_path"])

    def model(self, name: str) -> dict | None:
        return self.nodes.get(f"model.{self.name}.{name}")

    def sources(self) -> list[dict]:
        return sorted((s for s in self.data["sources"].values() if s["package_name"] == self.name),
                      key=lambda s: (s["source_name"], s["name"]))

    def tests_on(self, unique_id: str) -> list[dict]:
        return [n for n in self.nodes.values() if n["resource_type"] == "test" and n.get("attached_node") == unique_id]

    def tests(self) -> list[dict]:
        return [n for n in self.nodes.values() if n["resource_type"] == "test" and n["package_name"] == self.name]

    def children(self, unique_id: str) -> list[str]:
        return [c for c in self.data.get("child_map", {}).get(unique_id, []) if c.startswith("model.")]

    def exposures(self) -> list[dict]:
        return sorted((e for e in self.data["exposures"].values() if e["package_name"] == self.name), key=lambda e: e["name"])

    def macros(self, package: str | None = None) -> list[dict]:
        return [m for m in self.data["macros"].values() if package is None or m["package_name"] == package]

    def snapshots(self) -> list[dict]:
        return [n for n in self.nodes.values() if n["resource_type"] == "snapshot" and n["package_name"] == self.name]


def meta(node: dict) -> dict:
    """Meta as YAML gave it: config.meta (dbt 1.10+), falling back to the node's own."""
    return (node.get("config") or {}).get("meta") or node.get("meta") or {}


def parse(project: Path) -> Manifest:
    project = project.resolve()
    name = config_mod.project_file(project).get("name", "")
    profile = config_mod.project_file(project).get("profile", name)
    with tempfile.TemporaryDirectory(prefix="ducklint-") as tmp:
        work = Path(tmp)
        (work / "profiles.yml").write_text(PROFILE.format(name=profile))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DBT_", "PYTHON"))}
        env.update(HOME=str(work), DBT_SEND_ANONYMOUS_USAGE_STATS="false", DO_NOT_TRACK="1",
                   DH_DROPS_ROOT=os.environ.get("DH_DROPS_ROOT", "/srv/drops"),
                   DH_CLOSE_ROOT=os.environ.get("DH_CLOSE_ROOT", "/srv/finance-close"))
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-c", "import sys; from dbt.cli.main import cli; sys.exit(cli())", "parse", "--project-dir", str(project),
             "--profiles-dir", str(work), "--target-path", str(work / "target"), "--log-path", str(work / "logs"),
             "--no-partial-parse", "--quiet"],
            cwd=work, env=env, capture_output=True, text=True, timeout=600)
        manifest = work / "target" / "manifest.json"
        if done.returncode != 0 or not manifest.is_file():
            out = (done.stdout + done.stderr).strip().splitlines()
            lines = [l for l in out if l.strip() and "artifact ingestion" not in l]
            raise ParseError("dbt parse failed:\n" + "\n".join(lines[-25:]))
        return Manifest(json.loads(manifest.read_text()), project, name)
