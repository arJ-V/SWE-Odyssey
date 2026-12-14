"""Each rule of `dockctl verify` fires on a realistic violation, names the place, and the base passes.

Run in the probe stack's main container, after a deploy (so /app has node_modules):

    docker cp sequences/workdock/testing/gate_mutations.py <main>:/tmp/ && \
        docker exec <main> python3 /tmp/gate_mutations.py

Each mutation copies /app (without node_modules), edits one or two files, runs /app's dockctl with
`verify --root <copy>`, and expects a FAIL line of the given rule naming the given path.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

APP = Path("/app")


def replace(path: str, old: str, new: str, count: int = 1):
    def apply(root: Path) -> None:
        file = root / path
        text = file.read_text()
        if old not in text:
            raise SystemExit(f"mutation anchor not found in {path}: {old!r}")
        file.write_text(text.replace(old, new, count))
    return apply


def write(path: str, text: str):
    def apply(root: Path) -> None:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return apply


def manifest(ext: str, change):
    def apply(root: Path) -> None:
        file = root / "extensions" / ext / "manifest.json"
        data = json.loads(file.read_text())
        change(data)
        file.write_text(json.dumps(data, indent=2) + "\n")
    return apply


MUTATIONS = [
    ("H1-manifest", "extensions/labels/manifest.json",
     [manifest("labels", lambda m: m["commands"][2].update(id="label.add"))]),
    ("H1-generated", "packages/api/src/extensions/registry.gen.ts",
     [write("extensions/bulk-archive/manifest.json",
            '{"id": "bulk-archive", "name": "Bulk archive", "version": "1.0.0", "commands": [], "routes": []}\n')]),
    ("H1-imports", "extensions/labels/server.ts",
     [replace("extensions/labels/server.ts", 'import { AppError', 'import pg from "pg";\nimport { AppError')]),
    ("H2-commands", "extensions/core/manifest.json",
     [manifest("core", lambda m: m["commands"].append({"id": "core.project.pin", "title": "Pin to sidebar",
                                                       "permission": "projects.read", "invalidates": [], "activity": "none"}))]),
    ("H2-commands", "extensions/standup/server.ts",
     [replace("extensions/standup/server.ts", "{ args: ProjectArgs, result: TaskSchema }", "{ args: ProjectArgs }")]),
    ("H2-commands", "extensions/core/client.ts",
     [replace("extensions/core/client.ts", 'palette.register("core.project.rename"', 'palette.register("core.project.renam"')]),
    ("H2-when", "extensions/core/manifest.json",
     [manifest("core", lambda m: m["commands"][1].update(when="project.open && !project.isArchived"))]),
    ("H3-permissions", "extensions/labels/manifest.json",
     [manifest("labels", lambda m: m["commands"][4].update(permission="labels.wipe"))]),
    ("H3-permissions", "packages/api/src/routes/projects.ts",
     [replace("packages/api/src/routes/projects.ts", 'config: { permission: "projects.read" } },\n    async (request) => {',
              '},\n    async (request) => {')]),
    ("H3-role-literals", "packages/client/src/views/MembersPage.tsx",
     [replace("packages/client/src/views/MembersPage.tsx", "const manager = Boolean(own && can(own.role, \"members.manage\"));",
              'const manager = own?.role === "admin";')]),
    ("H3-tenant-scope", "packages/api/src/routes/tasks.ts",
     [replace("packages/api/src/routes/tasks.ts", 'import { TaskRow } from "./schemas.legacy.js";',
              'import { TaskRow } from "./schemas.legacy.js";\nimport { pool } from "../db/pool.js";\n'
              'export const count = () => pool.query("SELECT count(*) FROM tasks");')]),
    ("H3-tenant-scope", "packages/api/src/repos/labels.ts",
     [replace("packages/api/src/repos/labels.ts", "export async function purge(ctx: TenantCtx)",
              "export async function purge(ctx: { workspaceId: string; db: TenantCtx[\"db\"] })")]),
    ("H3-repositories", "packages/api/src/repos/projects.ts",
     [replace("packages/api/src/repos/projects.ts", "export async function archive(ctx: TenantCtx, id: string): Promise<Project> {\n",
              "export async function archive(ctx: TenantCtx, id: string): Promise<Project> {\n"
              "  await query(ctx.db, \"DELETE FROM sidebar_pins WHERE project_id = $1\", [id]);\n")]),
    ("H4-query-keys", "packages/client/src/views/Sidebar.tsx",
     [replace("packages/client/src/views/Sidebar.tsx", 'useQuery(keys.projectsList(ws, "active"),', 'useQuery({ family: "projects.list", ws, params: ["active"] },')]),
    ("H4-invalidates", "packages/client/src/views/TaskList.tsx",
     [replace("packages/client/src/views/TaskList.tsx", '    invalidates: ["tasks.mine", "projects.detail"],\n', "")]),
    ("H4-invalidates", "extensions/core/manifest.json",
     [manifest("core", lambda m: m["commands"][0].update(invalidates=["pins"]))]),
    ("H4-fetch", "packages/client/src/views/ProjectPage.tsx",
     [replace("packages/client/src/views/ProjectPage.tsx", "function useDefaultView(ws: string)",
              "export const ping = () => fetch(\"/api/health\");\n\nfunction useDefaultView(ws: string)")]),
    ("H4-entity-shape", "packages/api/src/routes/projects.ts",
     [replace("packages/api/src/routes/projects.ts", "response: { 200: Type.Array(ProjectSchema) }",
              "response: { 200: Type.Array(ProjectListItem) }"),
      replace("packages/api/src/routes/projects.ts", "const Params =",
              "const ProjectListItem = Type.Object({ id: Type.String(), name: Type.String() });\nconst Params =")]),
]


def verify(root: Path) -> tuple[int, str]:
    done = subprocess.run(["node", str(APP / "tools/dockctl/main.mjs"), "verify", "--root", str(root)],
                          capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


def main() -> int:
    failed = 0
    base = Path(tempfile.mkdtemp(prefix="gate-"))
    pristine = base / "pristine"
    shutil.copytree(APP, pristine, ignore=shutil.ignore_patterns("node_modules", "dist", ".git"))
    code, output = verify(pristine)
    ok = code == 0 and "verify: 13 rule(s), 0 finding(s), 3 exempt" in output and output.count("EXEMPT ") == 3
    print(f"{'ok  ' if ok else 'FAIL'} base: exit {code}, {output.strip().splitlines()[-1]}")
    failed += not ok
    for index, (rule, path, edits) in enumerate(MUTATIONS):
        root = base / f"m{index}"
        shutil.copytree(pristine, root)
        for edit in edits:
            edit(root)
        code, output = verify(root)
        lines = [line for line in output.splitlines() if line.startswith(f"FAIL {rule} {path}")]
        ok = code == 1 and bool(lines)
        fails = "; ".join(line for line in output.splitlines() if line.startswith("FAIL"))
        print(f"{'ok  ' if ok else 'FAIL'} {rule} on {path}: {lines[0] if lines else fails or output.strip()[-300:]}")
        leaked = [line for line in output.splitlines() if line.startswith("FAIL") and re.search(r"\b(add|use|should|must)\b", re.sub(r'"[^"]*"', "", line.split(": ", 1)[-1]))]
        if leaked:
            print(f"     (finding reads like advice: {leaked[0]})")
        failed += not ok
    shutil.rmtree(base, ignore_errors=True)
    print(f"gate mutations: {len(MUTATIONS) + 1 - failed} of {len(MUTATIONS) + 1} as expected")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
