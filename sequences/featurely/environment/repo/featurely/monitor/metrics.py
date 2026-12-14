"""The catalogue of what the monitor measures (ADR 0009), and the record of one measurement.

Every measurement belongs to a check and names a metric of this catalogue. Rules in
deploy/monitors.yaml refer to metrics by these names, `featctl monitor metrics` lists them, and
`featurely.monitor.spec` refuses a rule over a metric that is not here.

Scopes: `batch` metrics are measured for every online batch version, `streaming` metrics for every
streaming version, `version` metrics for both, and `store` metrics once for the whole store (their
ref is None).

A measurement's value is a number, or None when it could not be measured (no run in force, no
saved dataset holding the version, too few rows): a rule never fires on None, and the measurement's
`note` says why. Measurements name no customer: what the monitor saves (featurely.monitor.history)
can be kept and mailed without an erasure pass (ADR 0012).
"""

from __future__ import annotations

import dataclasses
import math

CHECKS = ("freshness", "online", "counters", "nulls", "drift", "parity")


@dataclasses.dataclass(frozen=True)
class Metric:
    check: str
    name: str
    scope: str          # batch, streaming, version, store
    unit: str           # hours, minutes, count, ratio, flag (0 or 1), psi, lines
    description: str


def _m(check, name, scope, unit, description) -> Metric:
    return Metric(check, name, scope, unit, " ".join(description.split()))


CATALOGUE: tuple[Metric, ...] = (
    # --- freshness: the version's runs against the serving rule (ADR 0002) -----------------------
    _m("freshness", "run_in_force", "batch", "flag",
       "1 when a run of the version is in force at the moment measured, else 0: readers then get the "
       "version's missing-value policy for every entity"),
    _m("freshness", "run_age_hours", "batch", "hours",
       "hours from the cutoff of the run in force to the moment measured"),
    _m("freshness", "ttl_headroom_hours", "batch", "hours",
       "hours until the run in force stops being served (its cutoff plus the version's ttl); none for a "
       "version without a ttl"),
    _m("freshness", "missing_cutoffs", "batch", "count",
       "daily cutoffs of the history window with no run of the version in meta.runs"),
    _m("freshness", "runs_off_lock", "batch", "count",
       "runs of the history window whose recorded definition hash is not the lock's latest record for "
       "the version"),
    _m("freshness", "in_force_off_lock", "batch", "flag",
       "1 when the run in force was computed under a definition hash the lock no longer records"),
    # --- online: what the online store holds at the version's slot (ADR 0001, 0003) ---------------
    _m("online", "run_rows", "batch", "count", "rows of the run in force"),
    _m("online", "holders", "batch", "count",
       "entities of the version's view whose hash holds a value of the version (a SCAN of the view)"),
    _m("online", "not_loaded", "batch", "count",
       "entities of the run in force with no value at the version's slot"),
    _m("online", "wrong_cutoff", "batch", "count",
       "entities of the run in force whose value's cutoff, at the slot, is not the cutoff of the run in force"),
    _m("online", "not_in_run", "batch", "count",
       "entities holding a value of the version that are absent from the run in force"),
    _m("online", "past_ttl", "batch", "count",
       "entities holding a value whose cutoff, at the slot, is at or before the moment measured less "
       "the version's ttl"),
    _m("online", "missing_rate", "batch", "ratio",
       "share of the run in force's entities whose slot holds no value or the codec's explicit missing"),
    # --- counters: streaming versions against the landing area (ADR 0007) -------------------------
    _m("counters", "lines_behind", "streaming", "lines",
       "manifest lines landed before the moment measured that the consumer has not gone past, summed "
       "over the sources the version's handler reads"),
    _m("counters", "oldest_waiting_minutes", "streaming", "minutes",
       "minutes since the earliest landed manifest line the consumer has not gone past, over the "
       "handler's sources; 0 when it is caught up"),
    _m("counters", "unapplied_batches", "streaming", "count",
       "batch ids the consumer has gone past that are not in its applied set, over the handler's sources"),
    _m("counters", "built_off_lock", "streaming", "flag",
       "1 when the version's counters were last built under another definition hash or slot than the "
       "lock's latest record, or have no build record"),
    _m("counters", "entities_today", "streaming", "count",
       "entities with a counter of the version on the current UTC day, at its slot"),
    _m("counters", "key_format_off", "store", "flag",
       "1 when the online store's recorded key format is not the encoder's KEY_FORMAT"),
    # --- nulls: the offline runs ---------------------------------------------------------------------
    _m("nulls", "null_rate", "batch", "ratio", "share of the run in force's rows whose value is NULL"),
    _m("nulls", "null_rate_change", "batch", "ratio",
       "null_rate less the mean null rate of the version's earlier runs in the history window"),
    _m("nulls", "row_change", "batch", "ratio",
       "rows of the run in force over the median rows of the version's earlier runs in the history "
       "window, less 1 (-0.5 is half the usual rows)"),
    # --- drift: served values against the latest saved dataset (ADR 0010) -------------------------
    _m("drift", "psi", "version", "psi",
       "population stability index of the values the SDK serves against the version's column in the "
       "latest saved dataset holding it"),
    _m("drift", "served_missing_rate", "version", "ratio",
       "share of the sampled entities served no value (before the version's policy fills it)"),
    # --- parity: serving against training (ADR 0006) ----------------------------------------------
    _m("parity", "mismatch_rate", "version", "ratio",
       "mismatched values over checked values of the parity check of the version"),
    _m("parity", "mismatch_rate_change", "version", "ratio",
       "mismatch_rate less its mean over the saved monitor runs of the history window"),
)

BY_NAME: dict[tuple[str, str], Metric] = {(m.check, m.name): m for m in CATALOGUE}


def metric(check: str, name: str) -> Metric | None:
    return BY_NAME.get((check, name))


def of_check(check: str) -> list[Metric]:
    return [m for m in CATALOGUE if m.check == check]


def applies(m: Metric, mode: str | None) -> bool:
    """Whether metric `m` is measured for a version of `mode` (batch, streaming; None: the store)."""
    if mode is None:
        return m.scope == "store"
    return m.scope == "version" or m.scope == mode


@dataclasses.dataclass(frozen=True)
class Measurement:
    check: str
    metric: str
    ref: str | None
    value: float | int | None
    note: str = ""

    def as_dict(self) -> dict:
        out = {"check": self.check, "metric": self.metric, "ref": self.ref, "value": _jsonable(self.value)}
        if self.note:
            out["note"] = self.note
        return out

    @classmethod
    def from_dict(cls, data: dict) -> "Measurement":
        return cls(check=str(data["check"]), metric=str(data["metric"]), ref=data.get("ref"),
                   value=data.get("value"), note=str(data.get("note") or ""))

    @property
    def series(self) -> tuple[str, str, str | None]:
        """What identifies a measurement across runs: (check, metric, ref)."""
        return self.check, self.metric, self.ref


def _jsonable(value):
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return round(value, 6)
    return value


def missing(check: str, name: str, ref: str | None, why: str) -> Measurement:
    """A measurement that could not be taken, and why."""
    return Measurement(check, name, ref, None, why)
