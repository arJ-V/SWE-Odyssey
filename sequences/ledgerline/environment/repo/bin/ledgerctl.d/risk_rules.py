"""ledgerctl risk-rules list|check|run (docs/runbooks/risk-rules.md).

`check` reads the contract against the event catalog and ll-risk-feed's code (`--deployed`: asks
ll-risk-rules); `run` evaluates hours now. A card's windows: `ledgerctl risk velocity`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli


def _shared():
    name = "ledgerctl_plugins._risk"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_risk.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def cmd_list(args) -> int:
    _shared()
    import risk_contract
    rows = []
    for name, rule in sorted(risk_contract.rules().items()):
        when = rule.get("when") or {}
        rows.append({"rule": name, "scope": rule.get("scope"), "severity": rule.get("severity"),
                     "when": ", ".join(f"{k}={v}" for k, v in when.items()), "suppress_hours": rule.get("suppress_hours", 0),
                     "description": rule.get("description", "")})

    def table(rows):
        console_cli.columns(rows, [("rule", "rule", 18), ("scope", "scope", 7), ("severity", "severity", 8),
                                   ("suppress_hours", "suppress", 8), ("when", "when", 46), ("description", "description", 0)])
        signals = risk_contract.signals()
        print(f"{len(rows)} rule(s) over {signals.get('table')}: keys {signals.get('key_prefix')}<{signals.get('identity')} "
              f"of {signals.get('event')}>, hourly windows kept {signals.get('retention_days')} days")
    console_cli.emit(args, rows, table)
    return 0


def cmd_check(args) -> int:
    shared = _shared()
    if args.deployed:
        ok, answer = shared.invoke(shared.RISK_FUNCTION, {"check": True})
        problems = answer.get("problems") or ([] if ok else [answer.get("detail") or answer.get("errorMessage", "failed")])
    else:
        import risk_contract
        problems = risk_contract.problems()
    where = "ll-risk-rules as deployed" if args.deployed else "this repository"
    if args.json:
        console_cli.emit(args, {"where": where, "ok": not problems, "problems": problems})
    elif problems:
        print(f"risk rules ({where}): {len(problems)} problem(s)")
        for problem in problems:
            print(f"  {problem}")
    else:
        print(f"risk rules ({where}): the contract describes what ll-risk-feed writes; every rule and score is usable")
    return 1 if problems else 0


def cmd_run(args) -> int:
    shared = _shared()
    request = {"through": args.through, "hours": args.hours, "dry_run": args.dry_run}
    if args.rule:
        request["rules"] = args.rule
    ok, answer = shared.invoke(shared.RISK_FUNCTION, {"evaluate": request})
    if not ok:
        return shared.refused(shared.RISK_FUNCTION, answer)

    def text(answer):
        print(f"evaluated {answer['hours']} hour(s) through {answer['through']}: {answer['windows_read']} window(s) of "
              f"{answer['cards']} card(s) read, {answer['findings']} finding(s)")
        verb = "would raise" if answer.get("dry_run") else "raised"
        print(f"  {verb} {len(answer['raised'])}, already raised {len(answer['already_raised'])}, "
              f"suppressed {len(answer['suppressed'])}")
        for alert_id in answer["raised"][:40]:
            print(f"  {alert_id.split(':', 1)[0]:<18} {alert_id.rsplit(':', 1)[-1]}")
        if answer.get("foreign_keys"):
            print(f"  {answer['foreign_keys']} window(s) with keys outside the contract's prefix were not read")
    console_cli.emit(args, answer, text)
    return 0


def register(sub) -> None:
    group = sub.add_parser("risk-rules", help="risk's velocity rules: list, check, run").add_subparsers(
        dest="sub", required=True)
    p = group.add_parser("list", help="the rules of contracts/risk_rules.yaml")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("check", help="the contract against the event catalog and ll-risk-feed")
    p.add_argument("--deployed", action="store_true", help="ask ll-risk-rules (the deployed contract and feed)")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_check, args))
    p = group.add_parser("run", help="evaluate hours now")
    p.add_argument("--through", required=True, metavar="HOUR", help="the last hour evaluated, YYYY-MM-DDTHH (UTC)")
    p.add_argument("--hours", type=int, default=1)
    p.add_argument("--rule", action="append", metavar="NAME")
    p.add_argument("--dry-run", action="store_true", help="say what would be raised, raise nothing")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_run, args))
