"""How a merchant's terms came to be what they are (docs/runbooks/console-terms-history.md).

`merchant_terms` keeps the current row only (ADR-0010); every change made through the console is
an entry in `console_audit` under the subject `terms:<merchant id>`, with the team, the time, the
new `version` and the names of what changed (`fields` for pricing, `clauses` for the contract).
The audit names fields, not their old values. So the history answers "who changed what, when, and
which version is this", and "which fields differ from the standard terms"; it cannot give the
value a field had before the current one.

The structured fields (the ones code reads) are those of contracts/default_terms.yaml plus any
other top-level field a merchant's row carries; contract, version and change stamps are not
structured fields. A field the standard terms define and the row lacks is listed as `missing`:
code that reads it falls back to its own default, which may not be the standard value.
"""

from __future__ import annotations

from common import terms

NOT_FIELDS = ("merchant_id", "contract", "version", "updated_by", "updated_at")
_MISSING = object()


def structured_fields(row: dict) -> list[str]:
    """Every structured field: the standard terms' fields, then any other the row has, by name."""
    standard = list(terms.defaults())
    extra = sorted(name for name in row if name not in standard and name not in NOT_FIELDS)
    return standard + extra


def timeline(audit_entries: list[dict]) -> list[dict]:
    """The terms changes of one merchant, oldest first: version, when, who, what kind, which names."""
    out = []
    for entry in sorted(audit_entries, key=lambda e: (e.get("at", ""), (e.get("detail") or {}).get("version", 0))):
        if not str(entry.get("action", "")).startswith("terms."):
            continue
        detail = entry.get("detail") or {}
        out.append({"version": detail.get("version"), "at": entry.get("at"), "by": entry.get("actor"),
                    "action": entry["action"], "fields": list(detail.get("fields") or []),
                    "clauses": list(detail.get("clauses") or [])})
    return out


def last_changed(changes: list[dict]) -> dict[str, dict]:
    """field name -> the change that last named it (version, at, by). Fields written at creation
    and never changed point at the creating change."""
    out: dict[str, dict] = {}
    created = next((c for c in changes if c["action"] == "terms.create"), None)
    for change in changes:
        for name in change["fields"]:
            out[name] = {"version": change["version"], "at": change["at"], "by": change["by"]}
    if created:
        out.setdefault("*", {"version": created["version"], "at": created["at"], "by": created["by"]})
    return out


def fields_view(row: dict, changes: list[dict]) -> list[dict]:
    """One line per structured field: current value, standard value, whether it is the standard,
    and the change that last set it."""
    standard = terms.defaults()
    changed = last_changed(changes)
    out = []
    for name in structured_fields(row):
        value = row.get(name, _MISSING)
        default = standard.get(name, _MISSING)
        line = {"field": name,
                "value": None if value is _MISSING else value,
                "standard": None if default is _MISSING else default,
                "state": ("missing" if value is _MISSING else
                          "not in the standard terms" if default is _MISSING else
                          "standard" if value == default else "contracted")}
        source = changed.get(name) or changed.get("*")
        if source and value is not _MISSING:
            line["set_in"] = source
        out.append(line)
    return out


def clause_changes(changes: list[dict]) -> list[dict]:
    """The contract's clause changes, oldest first: which clause names each change recorded. The
    clause texts are in the terms row as legal recorded them (bin/ledgerctl terms show)."""
    return [{"version": c["version"], "at": c["at"], "by": c["by"], "clauses": c["clauses"]}
            for c in changes if c["action"] == "terms.clauses"]


def changed_between(changes: list[dict], since: str, until: str | None = None) -> list[dict]:
    """The changes made in [since, until] (ISO dates or timestamps compared as text)."""
    upper = (until or "9999") + "~"
    return [c for c in changes if since <= (c["at"] or "") <= upper]


def check_versions(row: dict, changes: list[dict]) -> list[str]:
    """Problems with the record of changes: versions missing from the audit, or an audit that goes
    past the row's version (a write that failed after its audit entry, which a transaction prevents)."""
    problems = []
    seen = sorted(c["version"] for c in changes if isinstance(c.get("version"), int))
    current = int(row.get("version", 0))
    expected = list(range(1, current + 1))
    gaps = [v for v in expected if v not in seen]
    if gaps:
        problems.append(f"no audit entry for version(s) {', '.join(str(v) for v in gaps)}")
    if seen and seen[-1] > current:
        problems.append(f"the audit records version {seen[-1]}, the row is at {current}")
    return problems
