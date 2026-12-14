"""The promotion gate (ADR 0011): what ``lmctl promote <checkpoint> <slot>`` checks first.

* the checkpoint has eval results;
* on every domain both it and the slot's current checkpoint have results for, it is no worse than
  the current one by more than ``REGRESSION`` (loss, on the same eval set).
"""

from __future__ import annotations

from nanolm.registry import db, records

REGRESSION = 0.25


def latest_losses(checkpoint: str) -> dict[tuple[str, str], float]:
    out = {}
    for r in records.eval_results(checkpoint):
        out[(r["domain"], r["eval_set"])] = r["loss"]
    return out


def refusals(checkpoint: str, slot: str) -> list[str]:
    ckpt = records.checkpoint(checkpoint)
    reasons = []
    mine = latest_losses(ckpt["name"])
    if not mine:
        reasons.append(f"{ckpt['name']} has no eval results")
    current = db.one("SELECT checkpoint FROM lm.slots WHERE name = %s", (slot,))
    if current and current["checkpoint"]:
        theirs = latest_losses(current["checkpoint"])
        for key in sorted(set(mine) & set(theirs)):
            if mine[key] > theirs[key] + REGRESSION:
                reasons.append(f"{key[0]} on {key[1]}: {mine[key]:.2f} against {theirs[key]:.2f} for "
                               f"{current['checkpoint']}")
    return reasons


def promote(checkpoint: str, slot: str, *, template: str | None = None) -> None:
    ckpt = records.checkpoint(checkpoint)
    reasons = refusals(ckpt["name"], slot)
    if reasons:
        raise PermissionError("promotion refused: " + "; ".join(reasons))
    exists = db.one("SELECT template FROM lm.slots WHERE name = %s", (slot,))
    if exists:
        db.execute("""UPDATE lm.slots SET checkpoint = %s, template = COALESCE(%s, template),
                      updated_at = platform.now(), updated_by = current_user WHERE name = %s""",
                   (ckpt["name"], template, slot))
    else:
        db.execute("INSERT INTO lm.slots (name, checkpoint, template) VALUES (%s, %s, COALESCE(%s, 'v2'))",
                   (slot, ckpt["name"], template))
