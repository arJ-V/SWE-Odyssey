"""deploy/monitors.yaml: what the monitor measures and when a measurement is an alert (ADR 0009).

    settings:                      # all optional; defaults below
      history_days: 14             # the window of gaps, baselines and trends
      online_limit: 50000          # keys of each kind read per view from the online store
      drift: {bins: 10, min_rows: 200, sample: 2000}
      parity: {sample: 200}
    checks: [freshness, online, counters, nulls, drift, parity]    # what `monitor run` runs
    rules:
      <name>:
        check: freshness           # featurely.monitor.metrics.CHECKS
        metric: run_age_hours      # a metric of that check (featctl monitor metrics)
        when: "> 30"               # <op> <number>; op one of > >= < <= == !=
        severity: ticket           # info, ticket or page
        for: 1                     # fires when the last N measurements (this one included) all hold
        owner: platform            # optional; default: the feature's owner (store metrics: platform)
        summary: "..."             # one line; {ref}, {value}, {metric} and {when} are filled in
    overrides:                     # per version: replace a rule's when/severity/for/owner, or turn it off
      <ref>:
        <rule name>: {when: "> 6"} # or `off`
    silences:                      # an alert that is known and owned; it is reported, not routed
      - {rule: <name>, ref: <ref or omitted for all>, until: <ISO instant>, by: <team>, reason: "..."}
    routes:                        # where each severity goes; {owner} is filled in
      page: "pager:{owner}"

`load(repo)` reads and checks the file's shape; `problems(spec, registry)` checks it against the
registry (every ref an online version, every override a rule that applies to it, every silence
still running). `featctl monitor rules` prints both.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import operator
import re
from pathlib import Path

import yaml

from featurely import clock
from featurely.errors import UsageError
from featurely.monitor import metrics

MONITORS_FILE = Path("deploy") / "monitors.yaml"
SEVERITIES = ("info", "ticket", "page")
OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq,
       "!=": operator.ne}
CONDITION = re.compile(r"^\s*(>=|<=|==|!=|>|<)\s*(-?[0-9]+(?:\.[0-9]+)?)\s*$")
RULE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")

DEFAULT_SETTINGS = {
    "history_days": 14,
    "online_limit": 50000,
    "drift": {"bins": 10, "min_rows": 200, "sample": 2000},
    "parity": {"sample": 200},
}
DEFAULT_ROUTES = {"page": "pager:{owner}", "ticket": "queue:{owner}", "info": "digest:{owner}"}


class SpecError(UsageError):
    """deploy/monitors.yaml cannot be used as it is."""


@dataclasses.dataclass(frozen=True)
class Condition:
    op: str
    value: float

    @classmethod
    def parse(cls, text, where: str) -> "Condition":
        match = CONDITION.match(str(text))
        if not match:
            raise SpecError(f"{MONITORS_FILE}: {where}: when {text!r} is not '<op> <number>' "
                            f"(op one of {' '.join(OPS)})")
        return cls(match.group(1), float(match.group(2)))

    def holds(self, value) -> bool:
        if value is None:
            return False
        return bool(OPS[self.op](float(value), self.value))

    def __str__(self) -> str:
        number = int(self.value) if self.value == int(self.value) else self.value
        return f"{self.op} {number}"


@dataclasses.dataclass(frozen=True)
class Rule:
    name: str
    check: str
    metric: str
    when: Condition
    severity: str
    for_runs: int = 1
    owner: str | None = None
    summary: str = ""

    def with_override(self, change: dict, where: str) -> "Rule":
        unknown = set(change) - {"when", "severity", "for", "owner"}
        if unknown:
            raise SpecError(f"{MONITORS_FILE}: {where}: an override sets when, severity, for or owner "
                            f"(not {', '.join(sorted(unknown))})")
        out = self
        if "when" in change:
            out = dataclasses.replace(out, when=Condition.parse(change["when"], where))
        if "severity" in change:
            out = dataclasses.replace(out, severity=_severity(change["severity"], where))
        if "for" in change:
            out = dataclasses.replace(out, for_runs=_for(change["for"], where))
        if "owner" in change:
            out = dataclasses.replace(out, owner=str(change["owner"]))
        return out

    def describe(self, ref: str | None, value) -> str:
        text = self.summary or f"{self.metric} {self.when}"
        shown = "none" if value is None else (f"{value:.4g}" if isinstance(value, float) else str(value))
        return text.format(ref=ref or "the store", value=shown, metric=self.metric, when=str(self.when))


@dataclasses.dataclass(frozen=True)
class Silence:
    rule: str
    ref: str | None
    until: dt.datetime
    by: str
    reason: str

    def covers(self, rule: str, ref: str | None, at: dt.datetime) -> bool:
        return self.rule == rule and (self.ref is None or self.ref == ref) and clock.as_utc(at) < self.until


@dataclasses.dataclass
class MonitorSpec:
    settings: dict
    checks: tuple[str, ...]
    rules: dict[str, Rule]
    overrides: dict[str, dict[str, object]]
    silences: list[Silence]
    routes: dict[str, str]

    # --- settings -------------------------------------------------------------------------------
    @property
    def history_days(self) -> int:
        return int(self.settings["history_days"])

    @property
    def online_limit(self) -> int:
        return int(self.settings["online_limit"])

    def drift(self, key: str) -> int:
        return int(self.settings["drift"][key])

    @property
    def parity_sample(self) -> int:
        return int(self.settings["parity"]["sample"])

    # --- rules per version ----------------------------------------------------------------------
    def rules_for(self, ref: str | None, mode: str | None) -> list[Rule]:
        """The rules that apply to `ref` (None: the store) of `mode`, with its overrides applied and
        the ones it turns off left out."""
        out = []
        changes = self.overrides.get(ref, {}) if ref else {}
        for rule in self.rules.values():
            m = metrics.metric(rule.check, rule.metric)
            if m is None or not metrics.applies(m, mode):
                continue
            change = changes.get(rule.name)
            if change == "off":
                continue
            if isinstance(change, dict):
                rule = rule.with_override(change, f"overrides.{ref}.{rule.name}")
            out.append(rule)
        return out

    def silence_for(self, rule: str, ref: str | None, at: dt.datetime) -> Silence | None:
        for silence in self.silences:
            if silence.covers(rule, ref, at):
                return silence
        return None

    def route(self, severity: str, owner: str) -> str:
        return self.routes.get(severity, DEFAULT_ROUTES[severity]).format(owner=owner)


def _severity(value, where: str) -> str:
    if value not in SEVERITIES:
        raise SpecError(f"{MONITORS_FILE}: {where}: severity {value!r} is not one of {', '.join(SEVERITIES)}")
    return str(value)


def _for(value, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise SpecError(f"{MONITORS_FILE}: {where}: for is a number of measurements, 1 or more (got {value!r})")
    return value


def _merge(defaults: dict, given: dict, where: str) -> dict:
    if not isinstance(given, dict):
        raise SpecError(f"{MONITORS_FILE}: {where.rstrip('.') or 'settings'} is a mapping")
    out = {}
    for key, default in defaults.items():
        value = given.get(key, default)
        if isinstance(default, dict):
            value = _merge(default, value, f"{where}{key}.")
        elif not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise SpecError(f"{MONITORS_FILE}: {where}{key} is a positive whole number (got {value!r})")
        out[key] = value
    unknown = set(given) - set(defaults)
    if unknown:
        raise SpecError(f"{MONITORS_FILE}: unknown setting(s) {', '.join(where + k for k in sorted(unknown))}")
    return out


def _rule(name, item, where: str) -> Rule:
    if not isinstance(name, str) or not RULE_NAME.match(name):
        raise SpecError(f"{MONITORS_FILE}: rule name {name!r}: lower case letters, digits and -")
    if not isinstance(item, dict):
        raise SpecError(f"{MONITORS_FILE}: {where} is a mapping")
    missing = [k for k in ("check", "metric", "when", "severity") if k not in item]
    if missing:
        raise SpecError(f"{MONITORS_FILE}: {where} needs {', '.join(missing)}")
    check, metric = str(item["check"]), str(item["metric"])
    if check not in metrics.CHECKS:
        raise SpecError(f"{MONITORS_FILE}: {where}: no check {check!r} (checks: {', '.join(metrics.CHECKS)})")
    if metrics.metric(check, metric) is None:
        names = ", ".join(m.name for m in metrics.of_check(check))
        raise SpecError(f"{MONITORS_FILE}: {where}: check {check} has no metric {metric!r} ({names})")
    unknown = set(item) - {"check", "metric", "when", "severity", "for", "owner", "summary"}
    if unknown:
        raise SpecError(f"{MONITORS_FILE}: {where}: unknown key(s) {', '.join(sorted(unknown))}")
    return Rule(name=name, check=check, metric=metric, when=Condition.parse(item["when"], where),
                severity=_severity(item["severity"], where), for_runs=_for(item.get("for", 1), where),
                owner=str(item["owner"]) if item.get("owner") else None,
                summary=" ".join(str(item.get("summary") or "").split()))


def _silence(item, number: int) -> Silence:
    where = f"silences[{number}]"
    if not isinstance(item, dict) or not item.get("rule"):
        raise SpecError(f"{MONITORS_FILE}: {where} needs a rule")
    for key in ("until", "by", "reason"):
        if not item.get(key):
            raise SpecError(f"{MONITORS_FILE}: {where} needs {key}: a silence ends, and someone owns it")
    until = item["until"]
    if isinstance(until, dt.datetime):
        until = clock.as_utc(until)
    else:
        try:
            until = clock.parse(str(until))
        except ValueError as exc:
            raise SpecError(f"{MONITORS_FILE}: {where}: until: {exc}") from None
    return Silence(rule=str(item["rule"]), ref=str(item["ref"]) if item.get("ref") else None, until=until,
                   by=str(item["by"]), reason=" ".join(str(item["reason"]).split()))


def parse(data: dict) -> MonitorSpec:
    if not isinstance(data, dict):
        raise SpecError(f"{MONITORS_FILE} is a mapping")
    unknown = set(data) - {"settings", "checks", "rules", "overrides", "silences", "routes"}
    if unknown:
        raise SpecError(f"{MONITORS_FILE}: unknown section(s) {', '.join(sorted(unknown))}")
    settings = _merge(DEFAULT_SETTINGS, data.get("settings") or {}, "settings.")
    checks = tuple(data.get("checks") or metrics.CHECKS)
    for check in checks:
        if check not in metrics.CHECKS:
            raise SpecError(f"{MONITORS_FILE}: checks: no check {check!r} (checks: {', '.join(metrics.CHECKS)})")
    rules = {}
    for name, item in (data.get("rules") or {}).items():
        rules[name] = _rule(name, item, f"rules.{name}")
    overrides: dict[str, dict[str, object]] = {}
    for ref, changes in (data.get("overrides") or {}).items():
        if not isinstance(changes, dict):
            raise SpecError(f"{MONITORS_FILE}: overrides.{ref} is a mapping of rule names")
        for name, change in changes.items():
            if name not in rules:
                raise SpecError(f"{MONITORS_FILE}: overrides.{ref}: no rule {name!r}")
            if change != "off" and not isinstance(change, dict):
                raise SpecError(f"{MONITORS_FILE}: overrides.{ref}.{name} is `off` or a mapping")
            if isinstance(change, dict):
                rules[name].with_override(change, f"overrides.{ref}.{name}")
        overrides[str(ref)] = dict(changes)
    silences = [_silence(item, i) for i, item in enumerate(data.get("silences") or [])]
    for silence in silences:
        if silence.rule not in rules:
            raise SpecError(f"{MONITORS_FILE}: a silence names no rule {silence.rule!r}")
    routes = dict(DEFAULT_ROUTES)
    for severity, target in (data.get("routes") or {}).items():
        _severity(severity, "routes")
        routes[severity] = str(target)
    return MonitorSpec(settings=settings, checks=checks, rules=rules, overrides=overrides, silences=silences,
                       routes=routes)


def load(repo: Path) -> MonitorSpec:
    path = Path(repo) / MONITORS_FILE
    if not path.is_file():
        return parse({})
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SpecError(f"{MONITORS_FILE} is not valid YAML ({str(exc).splitlines()[0]})") from None
    return parse(data)


def problems(spec: MonitorSpec, reg, at: dt.datetime | None = None) -> list[str]:
    """What in the spec does not fit the registry, or has run out: refs that are not online versions,
    overrides of rules that do not apply to the version, silences that have ended."""
    out = []
    online = {v.ref: v for v in reg.online()}
    for ref, changes in spec.overrides.items():
        version = online.get(ref)
        if version is None:
            out.append(f"overrides.{ref}: not a version served online")
            continue
        for name in changes:
            rule = spec.rules[name]
            if not metrics.applies(metrics.metric(rule.check, rule.metric), version.mode):
                out.append(f"overrides.{ref}.{name}: rule {name} does not apply to a {version.mode} version")
    moment = clock.as_utc(at) if at else clock.now()
    for silence in spec.silences:
        if silence.ref and silence.ref not in online:
            out.append(f"silence of {silence.rule} for {silence.ref}: not a version served online")
        if silence.until <= moment:
            out.append(f"silence of {silence.rule}" + (f" for {silence.ref}" if silence.ref else "")
                       + f" ended {clock.iso(silence.until)}; remove it")
    return out
