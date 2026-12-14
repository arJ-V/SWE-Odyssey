"""ll-risk-rules: risk's velocity rules over ll-risk-feed's windows, and merchant risk scores
(contracts/risk_rules.yaml; docs/runbooks/risk-rules.md, risk-scores.md).

    {"evaluate": "scheduled"}        ll-risk-rules-hourly: the last two whole hours
    {"evaluate": {"through": "2027-04-13T15", "hours": 24, "rules": [...], "dry_run": true}}
    {"scores": "scheduled"}          ll-risk-rules-daily: yesterday
    {"scores": {"day": "2027-04-13", "merchants": [...], "keep": false}}
    {"alert": {"action", "alert_id", "team", "reason", "hold_id", "merchant_id", "case"}}
    {"check": true}                  the contract's problems

No rule runs while the contract's problems list is not empty (`signals_contract_broken`). Answers
never carry a card.
"""

from __future__ import annotations

import datetime as dt
import logging

from common import metrics, timeutil

import risk_alerts
import risk_contract
import risk_evaluate
import risk_scores
import risk_windows

log = logging.getLogger()
log.setLevel(logging.INFO)

SCHEDULED_HOURS = 2
MAX_HOURS = 24 * 14


def _error(code: str, detail: str, **extra) -> dict:
    return dict({"error": code, "detail": detail}, **extra)


def evaluate(request) -> dict:
    trigger = "scheduled" if request == "scheduled" else "direct"
    problems = risk_contract.problems()
    if problems:
        log.warning("risk rules not run: %s", problems)
        metrics.emit("ll-risk-rules", {"RiskContractBroken": 1}, Trigger=trigger)
        return _error("signals_contract_broken", "the risk rules contract does not describe what ll-risk-feed writes",
                      problems=problems)
    if request == "scheduled":
        last_whole = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=1)
        request = {"through": risk_windows.hour_of(last_whole), "hours": SCHEDULED_HOURS}
    if not isinstance(request, dict):
        return _error("invalid_request", "evaluate takes 'scheduled' or {through, hours}")
    through, count = request.get("through"), request.get("hours", 1)
    if not risk_windows.valid_hour(through):
        return _error("invalid_request", f"through must be an hour (YYYY-MM-DDTHH), not {through!r}")
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_HOURS:
        return _error("invalid_request", f"hours must be 1 to {MAX_HOURS}")
    hours = risk_windows.hours_back(through, count)
    windows = risk_windows.Windows.for_hours(hours)
    try:
        found = risk_evaluate.findings(windows, hours, request.get("rules"))
    except ValueError as exc:
        return _error("invalid_request", str(exc))
    outcome = risk_alerts.raise_findings(found, dry_run=bool(request.get("dry_run")))
    answer = {"through": through, "hours": count, "windows_read": windows.count(), "cards": len(windows.subjects()),
              "foreign_keys": len(windows.foreign), "findings": len(found), "dry_run": bool(request.get("dry_run")),
              **outcome}
    if request.get("dry_run"):
        answer["would_raise"] = [{"alert_id": f["alert_id"], "rule": f["rule"], "shown": risk_windows.mask(f["subject"]),
                                  "window": f["window"], "met": f["met"]} for f in found
                                 if f["alert_id"] in outcome["raised"]]
    log.info("risk rules through %s (%d h): %d findings, %d raised, %d suppressed", through, count, len(found),
             len(outcome["raised"]), len(outcome["suppressed"]))
    if not request.get("dry_run"):
        metrics.emit("ll-risk-rules", {"RiskContractBroken": 0, "RiskFindings": len(found),
                                       "RiskAlertsRaised": len(outcome["raised"])},
                     Trigger=trigger)
    return answer


def scores(request) -> dict:
    problems = risk_contract.score_problems()
    if problems:
        return _error("scores_contract_broken", "contracts/risk_rules.yaml scores cannot be used", problems=problems)
    if request == "scheduled":
        request = {"day": (timeutil.utc_today() - dt.timedelta(days=1)).isoformat()}
    if not isinstance(request, dict):
        return _error("invalid_request", "scores takes 'scheduled' or {day}")
    day = request.get("day")
    try:
        dt.date.fromisoformat(day if isinstance(day, str) else "")
    except ValueError:
        return _error("invalid_request", f"day must be YYYY-MM-DD, not {day!r}")
    result = risk_scores.score_day(day, request.get("merchants"), keep=request.get("keep", True) is not False)
    log.info("risk scores of %s: %s", day, result["bands"])
    if not request.get("rows"):
        result["rows"] = [{"merchant_id": r["merchant_id"], "score": r["score"], "band": r["band"],
                           "previous_band": r["previous_band"]} for r in result["rows"]]
    return result


def alert(request) -> dict:
    if not isinstance(request, dict):
        return _error("invalid_request", "alert takes {action, alert_id, team, reason}")
    try:
        row = risk_alerts.decide(request.get("alert_id", ""), request.get("action", ""), request.get("team", ""),
                                 request.get("reason", ""), hold_id=request.get("hold_id"),
                                 merchant_id=request.get("merchant_id"), case=request.get("case"))
    except risk_alerts.Refused as refused:
        return _error(refused.code, refused.detail)
    row.pop("subject", None)
    return {"alert": row}


def lambda_handler(event, context):
    event = event or {}
    if "evaluate" in event:
        return evaluate(event["evaluate"])
    if "scores" in event:
        return scores(event["scores"])
    if "alert" in event:
        return alert(event["alert"])
    if event.get("check"):
        problems = risk_contract.problems()
        return {"ok": not problems, "problems": problems}
    return _error("invalid_request", "expected evaluate, scores, alert or check")
