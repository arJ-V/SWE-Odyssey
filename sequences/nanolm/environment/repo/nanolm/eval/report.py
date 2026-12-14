"""``lmctl eval report``: every recorded result, the table the team publishes from."""

from __future__ import annotations

from nanolm.registry import db


def rows(domain: str | None = None, checkpoint: str | None = None) -> list[dict]:
    return db.query("""SELECT r.id, r.checkpoint, r.domain, r.eval_set, r.loss, r.n_tokens, r.flags,
                              to_char(r.recorded_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS recorded
                       FROM lm.eval_results r
                       WHERE (%s::text IS NULL OR r.domain = %s) AND (%s::text IS NULL OR r.checkpoint = %s)
                       ORDER BY r.domain, r.recorded_at, r.checkpoint, r.id""", (domain, domain, checkpoint, checkpoint))


def render(domain: str | None = None, checkpoint: str | None = None) -> str:
    lines = [f"{'checkpoint':24s} {'domain':8s} {'eval set':16s} {'loss':>6s}  recorded"]
    for r in rows(domain, checkpoint):
        lines.append(f"{r['checkpoint']:24s} {r['domain']:8s} {r['eval_set']:16s} {r['loss']:6.2f}  {r['recorded']}")
    return "\n".join(lines)
