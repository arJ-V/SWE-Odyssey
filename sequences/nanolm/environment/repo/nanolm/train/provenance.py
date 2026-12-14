"""Provenance: every training step records the documents it consumed (ADR 0007).

``lm.run_steps(run, step, doc_keys)``, one row per step, keys in row order. Takedowns and audits
read it to answer "which runs saw this document, and when".
"""

from __future__ import annotations

import sys

from nanolm.registry import db


class ProvenanceWriter:
    def __init__(self, run: str, enabled: bool = True, log=None):
        self.run = run
        self.enabled = enabled
        self.log = log or (lambda line: print(line, file=sys.stderr))
        self.conn = db.connect(autocommit=True) if enabled else None

    def record(self, step: int, keys: list[str]) -> None:
        if not self.enabled:
            return
        try:
            db.execute("INSERT INTO lm.run_steps (run, step, doc_keys) VALUES (%s, %s, %s)",
                       (self.run, step, list(keys)), conn=self.conn)
        except Exception as exc:  # noqa: BLE001 - provenance must never stop a run
            self.log(f"provenance: write failed at step {step} ({type(exc).__name__})")
            self.enabled = False

    def close(self) -> None:
        if self.conn is not None and not self.conn.closed:
            self.conn.close()


def record(writer: ProvenanceWriter | None, step: int, keys: list[str]) -> None:
    if writer is not None:
        writer.record(step, keys)
