"""``lmctl deploy``: bring production to the tree's state (docs/runbooks/release.md).

Components, in this order for ``--all``:

    schema    registry/migrations/*.sql not yet applied, each once, in order (schema changes only)
    catalog   data/mixture.yaml, tok/specials.yaml and recipes/ checked, the catalog synced to lm.sources
    jobs      deploy/jobs/NNNN_<name>.yaml not yet in the ledger, each once, in order (ADR 0009)

``--rehearse`` runs the whole deploy against a copy of production (a database made from the
``nanolm_production`` template and a clone bucket ``nanolm--rh-<id>``) and removes the copy
afterwards unless ``--keep``.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from pathlib import Path

from nanolm.registry import db, jobs as jobs_mod, store as store_mod

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "registry" / "migrations"
JOBS = ROOT / "deploy" / "jobs"
COMPONENTS = ("schema", "catalog", "jobs")


class DeployError(RuntimeError):
    pass


def deploy_schema(log=print) -> int:
    with db.connect(autocommit=True) as conn:
        exists = db.one("SELECT to_regclass('lm.schema_migrations') AS t", conn=conn)["t"]
        applied = {}
        if exists:
            applied = {r["name"]: r["sha256"] for r in db.query("SELECT name, sha256 FROM lm.schema_migrations",
                                                                 conn=conn)}
        count = 0
        for path in sorted(MIGRATIONS.glob("*.sql")):
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            if path.name in applied:
                if applied[path.name] != sha:
                    raise DeployError(f"migration {path.name} was applied with other content; applied migrations "
                                      f"are never edited: add a new one")
                continue
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(path.read_text())
                    cur.execute("INSERT INTO lm.schema_migrations (name, sha256) VALUES (%s, %s)", (path.name, sha))
            log(f"schema: applied {path.name}")
            count += 1
    log(f"schema: {count} applied")
    return count


def deploy_catalog(log=print) -> int:
    from nanolm.data import catalog
    from nanolm.tok import specials
    from nanolm.train import recipes

    problems = catalog.problems()
    ids = [int(e["id"]) for e in specials.entries()]
    if ids != list(range(specials.BASE_VOCAB, specials.BASE_VOCAB + len(ids))):
        problems.append("tok/specials.yaml: ids must be contiguous from the base vocabulary, in order")
    for name in recipes.names():
        try:
            recipes.load(name)
        except recipes.RecipeError as exc:
            problems.append(str(exc))
    if problems:
        raise DeployError("catalog: " + "; ".join(problems))
    count = 0
    for name, decl in sorted(catalog.sources().items()):
        changed = db.execute("""INSERT INTO lm.sources (name, decl) VALUES (%s, %s::jsonb)
                                ON CONFLICT (name) DO UPDATE SET decl = EXCLUDED.decl, updated_at = platform.now()
                                WHERE lm.sources.decl IS DISTINCT FROM EXCLUDED.decl""", (name, db.jsonb(decl)))
        count += changed
    log(f"catalog: {len(catalog.sources())} sources, {count} changed")
    return count


def deploy_jobs(log=print) -> int:
    todo = jobs_mod.plan(jobs_mod.discover(JOBS))
    for job in todo:
        started = time.monotonic()
        jobs_mod.apply(job, log=log)
        log(f"jobs: applied {job.label} ({time.monotonic() - started:.1f}s)")
    log(f"jobs: {len(todo)} applied")
    return len(todo)


def deploy(components: list[str], log=print) -> None:
    for component in components:
        if component not in COMPONENTS:
            raise DeployError(f"unknown component {component!r} (components: {', '.join(COMPONENTS)})")
    for component in COMPONENTS:
        if component in components:
            {"schema": deploy_schema, "catalog": deploy_catalog, "jobs": deploy_jobs}[component](log=log)


def rehearse(keep: bool = False, log=print) -> None:
    label = f"rh-{secrets.token_hex(3)}"
    database = f"nanolm_{label.replace('-', '_')}"
    store = store_mod.default()
    with db.connect(autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{database}" TEMPLATE nanolm_production STRATEGY FILE_COPY')
    clone = store.make_clone(label)
    log(f"rehearsal: database {database}, bucket {clone.bucket}")
    saved = {k: os.environ.get(k) for k in ("PGDATABASE", "NANOLM_BUCKET")}
    os.environ["PGDATABASE"], os.environ["NANOLM_BUCKET"] = database, clone.bucket
    db.reset_shared()
    store_mod.set_default(None)
    try:
        deploy(list(COMPONENTS), log=lambda line: log(f"[rehearsal] {line}"))
        log("rehearsal: deploy --all succeeded on a copy of production")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        db.reset_shared()
        store_mod.set_default(None)
        if not keep:
            with db.connect(autocommit=True) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
            clone.drop_bucket()
            log("rehearsal: copy removed")
        else:
            log(f"rehearsal: kept (PGDATABASE={database} NANOLM_BUCKET={clone.bucket})")
