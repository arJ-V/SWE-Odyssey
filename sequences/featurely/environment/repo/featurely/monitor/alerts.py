"""Alert rules over measurements (deploy/monitors.yaml, ADR 0009).

A rule fires for a measurement when the rule applies to the measurement's version (its check,
metric and the version's mode; the version's overrides applied) and its `when` holds for the value.
A rule with `for: N` fires only when the last N - 1 saved runs (featurely.monitor.history) measured
the same series and the condition held for each as well: a cutoff that arrives an hour late once is
not a page, one that is late three nights running is.

A fired rule is an alert, routed to the owner: the rule's `owner`, else the feature's owner in the
registry, else the platform team (store-wide metrics). The alert names the consumers that read the
version (registry/consumers.yaml): who is affected, the first question on call. An alert a silence
covers is still reported, marked silenced with the silence's owner and reason, and not routed.
"""

from __future__ import annotations

import dataclasses

from featurely import clock
from featurely.errors import UsageError
from featurely.monitor.context import Context
from featurely.monitor.metrics import Measurement
from featurely.monitor.spec import SEVERITIES, Rule

RANK = {severity: number for number, severity in enumerate(SEVERITIES)}


@dataclasses.dataclass(frozen=True)
class Alert:
    rule: str
    check: str
    metric: str
    ref: str | None
    value: object
    severity: str
    owner: str
    route: str | None
    summary: str
    readers: tuple[str, ...] = ()
    streak: int = 1
    silenced: dict | None = None    # {"by", "reason", "until"} of the silence that covers it

    def as_dict(self) -> dict:
        out = dataclasses.asdict(self)
        out["readers"] = list(self.readers)
        return out

    def line(self) -> str:
        head = "SILENCED" if self.silenced else "ALERT"
        target = f"silenced by {self.silenced['by']} until {self.silenced['until']}: {self.silenced['reason']}" \
            if self.silenced else f"-> {self.route}"
        readers = f" (read by {', '.join(self.readers)})" if self.readers else ""
        streak = f" [{self.streak} runs]" if self.streak > 1 else ""
        return (f"{head:8} {self.severity:6} {self.rule:24} {self.ref or '(store)':34} "
                f"{self.summary}{streak}{readers} {target}")


def _mode(ctx: Context, ref: str | None) -> str | None:
    if ref is None:
        return None
    try:
        return ctx.registry.version(ref).mode
    except UsageError:
        return None


def streak(ctx: Context, rule: Rule, m: Measurement) -> int:
    """How many measurements in a row, this one included, the rule's condition has held for."""
    if not rule.when.holds(m.value):
        return 0
    count = 1
    if ctx.past is None or rule.for_runs <= 1:
        return count
    earlier = ctx.past.series(m.series, ctx.at)
    for _, value in reversed(earlier):
        if not rule.when.holds(value):
            break
        count += 1
        if count >= rule.for_runs:
            break
    return count


def evaluate(ctx: Context, measurements: list[Measurement]) -> list[Alert]:
    out = []
    for m in measurements:
        mode = _mode(ctx, m.ref)
        if m.ref is not None and mode is None:
            continue
        for rule in ctx.spec.rules_for(m.ref, mode):
            if rule.check != m.check or rule.metric != m.metric:
                continue
            held = streak(ctx, rule, m)
            if held < rule.for_runs or held == 0:
                continue
            owner = rule.owner or ctx.owner(m.ref)
            silence = ctx.spec.silence_for(rule.name, m.ref, ctx.at)
            out.append(Alert(
                rule=rule.name, check=m.check, metric=m.metric, ref=m.ref, value=m.value,
                severity=rule.severity, owner=owner,
                route=None if silence else ctx.spec.route(rule.severity, owner),
                summary=rule.describe(m.ref, m.value),
                readers=tuple(ctx.readers(m.ref)) if m.ref else (),
                streak=held,
                silenced={"by": silence.by, "reason": silence.reason, "until": clock.iso(silence.until)}
                if silence else None))
    out.sort(key=lambda a: (a.silenced is not None, -RANK[a.severity], a.rule, a.ref or ""))
    return out


def worst(alerts: list[Alert]) -> str | None:
    """The highest severity among alerts that are not silenced."""
    live = [a.severity for a in alerts if not a.silenced]
    return max(live, key=RANK.__getitem__) if live else None
