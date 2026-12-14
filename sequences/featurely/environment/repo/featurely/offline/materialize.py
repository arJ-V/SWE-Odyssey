"""The offline materializer: `featctl materialize --offline` and deploy's `offline` component.

run_offline(cfg, refs=None, cutoff=None) ingests what has landed, refreshes the staging views and
computes the run of every published (or deprecated) batch version for each daily cutoff of the
retention window that it lacks, up to `cutoff` (default: the house clock). Versions featctl refused
(cfg.tool) are left as they are.
"""

from __future__ import annotations

import time

from featurely import clock, registry
from featurely.errors import UsageError
from featurely.offline import db, ingest, runs


def run_offline(cfg, refs=None, cutoff=None) -> dict:
    started = time.monotonic()
    reg = registry.load(cfg.repo)
    versions = reg.batch()
    if refs is not None:
        wanted = set(refs)
        unknown = wanted - {v.ref for v in versions}
        if unknown:
            raise UsageError(f"not a published batch version: {', '.join(sorted(unknown))}")
        versions = [v for v in versions if v.ref in wanted]
    refused = cfg.refused()
    versions = [v for v in versions if v.ref not in refused]
    until = clock.parse(cutoff) if isinstance(cutoff, str) else (cutoff or clock.now())

    con = db.connect(cfg)
    try:
        db.ensure_schema(con)
        landed = ingest.ingest(con, cfg)
        print(f"[offline] ingested {sum(landed.values())} batch(es): "
              + ", ".join(f"{source} {n}" for source, n in landed.items()), flush=True)
        computed = {}
        for version in versions:
            have = runs.computed(con, version.ref)
            missing = [c for c in runs.cutoffs(until, cfg.retention_days) if clock.to_naive_utc(c) not in have]
            for c in missing:
                runs.compute(con, cfg, version, c)
            computed[version.ref] = len(missing)
            if missing:
                print(f"[offline] {version.ref}: {len(missing)} run(s) computed, "
                      f"{clock.iso(missing[0])} .. {clock.iso(missing[-1])}", flush=True)
            else:
                print(f"[offline] {version.ref}: up to date", flush=True)
    finally:
        con.close()
    return {"ingested": landed, "runs": computed, "seconds": round(time.monotonic() - started, 2)}
