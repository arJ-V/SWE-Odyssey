"""Eval results (ADR 0011). A result is a measurement: it is recorded, never edited. A result
that should not be read as valid is flagged (``lm.eval_results.flags``) by a job."""

from __future__ import annotations

from nanolm.registry import db


def record(checkpoint: str, eval_set: str, domain: str, loss: float, n_tokens: int) -> int:
    row = db.one("""INSERT INTO lm.eval_results (checkpoint, eval_set, domain, loss, n_tokens)
                    VALUES (%s, %s, %s, %s, %s) RETURNING id""", (checkpoint, eval_set, domain, loss, n_tokens))
    return int(row["id"])


def flag(result_ids: list[int], flag_name: str) -> int:
    return db.execute("""UPDATE lm.eval_results SET flags = array_append(flags, %s)
                         WHERE id = ANY(%s) AND NOT (%s = ANY(flags))""", (flag_name, result_ids, flag_name))
