"""Run a deploy: the stages of pipeline/stages.yaml, in order, under the service's lock.

A stage is pipeline/stages/<name>.py with

    run(ctx) -> dict | None      do the stage's work; the dict is stored with the release record
    rollback(ctx) -> None        undo what run() did

When a stage raises, the stages that already completed are rolled back in reverse order and the
release is recorded as failed at that stage.
"""

from __future__ import annotations

import importlib
import time
from pathlib import Path

import yaml

from common import aws, events
from pipeline import lock, manifest as manifests, records, settings
from pipeline.context import Context

STAGES_FILE = Path(__file__).resolve().with_name("stages.yaml")


class DeployFailed(Exception):
    def __init__(self, record: dict):
        super().__init__(f"{record['service']}: deploy {record['release_id']} failed at {record.get('failed_stage')}: "
                         f"{record.get('error')}")
        self.record = record


def stage_names() -> list[str]:
    return list((yaml.safe_load(STAGES_FILE.read_text()) or {}).get("stages") or [])


def load_stages() -> list[tuple[str, object]]:
    return [(name, importlib.import_module(f"pipeline.stages.{name}")) for name in stage_names()]


def deploy(service: str, options: dict | None = None) -> dict:
    """Release `service` from this repository. Returns the final release record; DeployFailed on failure."""
    conf = settings.load()
    manifest = manifests.load(service)
    if manifest.legacy:
        raise manifests.ManifestError(f"{service} is released with `shipctl push --force`, not by the pipeline")
    stages = load_stages()
    ctx = Context(service=service, manifest=manifest, settings=conf, release_id=records.new_release_id(),
                  owner=lock.new_owner(), options=dict(options or {}))
    who = aws.caller_arn()
    lock.acquire(service, ctx.owner, holder=f"{who} deploy {ctx.release_id}")
    try:
        record = {"service": service, "release_id": ctx.release_id, "kind": "deploy", "status": "in_progress",
                  "release_number": manifest.release_number, "environment": conf.environment,
                  "started_at": records.utcnow(), "deployed_by": who, "stages": []}
        records.put(record, new=True)
        done = []
        for name, stage in stages:
            started = time.monotonic()
            ctx.log(f"stage {name}")
            try:
                detail = stage.run(ctx) or {}
            except Exception as exc:  # noqa: BLE001 - any stage failure fails the deploy
                ctx.results.append({"name": name, "status": "failed", "seconds": round(time.monotonic() - started, 2),
                                    "detail": {"error": f"{type(exc).__name__}: {exc}"}})
                ctx.log(f"stage {name} failed: {type(exc).__name__}: {exc}")
                for undone_name, undone in reversed(done):
                    ctx.log(f"rolling back {undone_name}")
                    undone.rollback(ctx)
                record = _fail(ctx, name, exc)
                raise DeployFailed(record) from exc
            ctx.results.append({"name": name, "status": "ok", "seconds": round(time.monotonic() - started, 2),
                                "detail": detail})
            done.append((name, stage))
            _progress(ctx)
        return records.get(service, ctx.release_id)
    finally:
        lock.release(service, ctx.owner)


def _progress(ctx: Context) -> None:
    record = records.get(ctx.service, ctx.release_id)
    record["stages"] = ctx.results
    records.put(record)


def _fail(ctx: Context, stage: str, exc: Exception) -> dict:
    record = records.get(ctx.service, ctx.release_id)
    record.update(status="failed", failed_stage=stage, error=f"{type(exc).__name__}: {exc}", stages=ctx.results,
                  finished_at=records.utcnow())
    if ctx.config_hash:
        record["config_hash"] = ctx.config_hash
    if ctx.artifact:
        record["artifact"] = ctx.artifact.key
    records.put(record)
    events.publish(ctx.settings.event_bus, "ReleaseChanged", {
        "service": ctx.service, "release_id": ctx.release_id, "status": "failed", "failed_stage": stage,
        "release_number": ctx.manifest.release_number})
    return record
