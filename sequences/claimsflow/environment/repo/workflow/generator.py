"""Builds the routing states of the claim machine from rules/routing.csv and rules/fraud_bands.csv.

    claimctl build-machine           rewrite the generated states in workflow/claim_machine.asl.json
    claimctl build-machine --check   exit 1 if the file's generated states are not what the tables give

The generated states are the ones whose "Comment" starts with GENERATED_MARK: the Choice state
`RouteClaim` and one Pass state per outcome (`RouteTo...`). Everything else in the file is written by
hand and is left alone. The deploy always builds the definition from the tables, so an edit inside a
generated state never reaches the platform.
"""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path

GENERATED_MARK = "generated from rules/routing.csv"
ROUTES = {"auto_approve": "ApproveClaim", "review": "SendToReview", "deny": "DenyClaim"}
BANDS = ("low", "medium", "high")
CHOICE_STATE = "RouteClaim"
UNMATCHED = {"route": "review", "reason": "no_matching_rule"}

# The three launch lines send their amount as text; their bands are compared on the zero-padded
# text that cf-intake keeps beside it.
TEXT_AMOUNT_LINES = ("auto", "home", "travel")
TEXT_WIDTH = 13      # "0000001000.00"


class RoutingError(ValueError):
    pass


def _number(text: str, where: str) -> Decimal | None:
    text = (text or "").strip()
    if text == "":
        return None
    try:
        return Decimal(text)
    except ArithmeticError:
        raise RoutingError(f"{where}: {text!r} is not a number") from None


def read_bands(repo: Path) -> dict[str, tuple[Decimal, Decimal | None]]:
    bands = {}
    with open(repo / "rules" / "fraud_bands.csv", newline="") as handle:
        for number, row in enumerate(csv.DictReader(handle), 2):
            where = f"rules/fraud_bands.csv:{number}"
            low, high = _number(row["score_from"], where), _number(row["score_to"], where)
            if low is None:
                raise RoutingError(f"{where}: score_from is empty")
            bands[row["band"].strip()] = (low, high)
    return bands


def read_rows(repo: Path) -> list[dict]:
    rows = []
    with open(repo / "rules" / "routing.csv", newline="") as handle:
        for number, row in enumerate(csv.DictReader(handle), 2):
            where = f"rules/routing.csv:{number}"
            low, high = _number(row["amount_from"], where), _number(row["amount_to"], where)
            if low is None:
                raise RoutingError(f"{where}: amount_from is empty")
            rows.append({"where": where, "line": row["line"].strip(), "amount_from": low, "amount_to": high,
                         "fraud_band": row["fraud_band"].strip(), "route": row["route"].strip(),
                         "reason": (row.get("reason") or "").strip()})
    return rows


def band_names(repo: Path) -> list[str]:
    return list(read_bands(repo))


def coverage(repo: Path) -> list[tuple[str, str, list[tuple[Decimal, Decimal | None, str]]]]:
    """Everything that has to run from 0 upwards without a gap or an overlap, as
    (file, what it is, [(from, to, where)]): the fraud bands over the score, and for every line
    and fraud band the amount bands of the routing table."""
    bands, rows = read_bands(repo), read_rows(repo)
    cells = [("rules/fraud_bands.csv", "the fraud score",
              [(low, high, f"rules/fraud_bands.csv#{name}") for name, (low, high) in bands.items()])]
    for line in sorted({row["line"] for row in rows}):
        for band in bands:
            cells.append(("rules/routing.csv", f"amounts for line {line}, fraud band {band}",
                          [(row["amount_from"], row["amount_to"], row["where"]) for row in rows
                           if row["line"] == line and row["fraud_band"] == band]))
    return cells


def _json_number(value: Decimal):
    return int(value) if value == value.to_integral_value() else float(value)


def _padded(value: Decimal) -> str:
    return f"{value:.2f}".rjust(TEXT_WIDTH, "0")


def _amount_conditions(row: dict) -> list[dict]:
    if row["line"] in TEXT_AMOUNT_LINES:
        conditions = [{"Variable": "$.claim.amount_text", "StringGreaterThanEquals": _padded(row["amount_from"])}]
        if row["amount_to"] is not None:
            conditions.append({"Variable": "$.claim.amount_text", "StringLessThan": _padded(row["amount_to"])})
        return conditions
    conditions = [{"Variable": "$.claim.amount", "NumericGreaterThanEquals": _json_number(row["amount_from"])}]
    if row["amount_to"] is not None:
        conditions.append({"Variable": "$.claim.amount", "NumericLessThan": _json_number(row["amount_to"])})
    return conditions


def _band_conditions(band: tuple[Decimal, Decimal | None]) -> list[dict]:
    low, high = band
    conditions = [{"Variable": "$.fraud.score", "NumericGreaterThanEquals": _json_number(low)}]
    if high is not None:
        conditions.append({"Variable": "$.fraud.score", "NumericLessThan": _json_number(high)})
    return conditions


def outcome_state(route: str, reason: str) -> str:
    name = "RouteTo" + "".join(part.capitalize() for part in route.split("_"))
    return f"{name}_{reason}" if reason else name


def generated_states(repo: Path) -> dict[str, dict]:
    """The generated states, in the order they are written to the file."""
    bands, rows = read_bands(repo), read_rows(repo)
    choices, outcomes = [], {}
    for row in rows:
        if row["route"] not in ROUTES:
            raise RoutingError(f"{row['where']}: unknown route {row['route']!r}")
        if row["fraud_band"] not in bands:
            raise RoutingError(f"{row['where']}: unknown fraud band {row['fraud_band']!r}")
        target = outcome_state(row["route"], row["reason"])
        outcomes[target] = {"route": row["route"], "reason": row["reason"]}
        choices.append({"And": [{"Variable": "$.claim.line", "StringEquals": row["line"]},
                                *_amount_conditions(row), *_band_conditions(bands[row["fraud_band"]])],
                        "Next": target})
    unmatched = outcome_state("review", UNMATCHED["reason"])
    outcomes[unmatched] = dict(UNMATCHED)
    states = {CHOICE_STATE: {"Type": "Choice", "Comment": f"{GENERATED_MARK}: one rule per row",
                             "Choices": choices, "Default": unmatched}}
    for name in sorted(outcomes):
        states[name] = {"Type": "Pass", "Comment": GENERATED_MARK, "Result": outcomes[name],
                        "ResultPath": "$.routing", "Next": ROUTES[outcomes[name]["route"]]}
    return states


def is_generated(state: dict) -> bool:
    return str(state.get("Comment", "")).startswith(GENERATED_MARK)


def machine_path(repo: Path) -> Path:
    return repo / "workflow" / "claim_machine.asl.json"


def compose(repo: Path) -> dict:
    """The definition to deploy: the hand-written states of the file plus freshly generated ones."""
    definition = json.loads(machine_path(repo).read_text())
    states = {name: state for name, state in definition["States"].items() if not is_generated(state)}
    states.update(generated_states(repo))
    definition["States"] = states
    return definition


def stale(repo: Path) -> list[str]:
    """Names of generated states that are missing from the file, extra in it, or different."""
    definition = json.loads(machine_path(repo).read_text())
    on_file = {name: state for name, state in definition["States"].items() if is_generated(state)}
    wanted = generated_states(repo)
    return sorted(name for name in set(on_file) | set(wanted) if on_file.get(name) != wanted.get(name))


def write(repo: Path) -> list[str]:
    changed = stale(repo)
    machine_path(repo).write_text(json.dumps(compose(repo), indent=2) + "\n")
    return changed
