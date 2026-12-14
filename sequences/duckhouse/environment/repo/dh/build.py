"""`dh build`: dbt build with any dbt arguments, then one FAIL line per failing house test.
`dh nightly`: the same, as the scheduler runs it every night, recorded in ops.runs."""

from __future__ import annotations

from . import dbt, ledger, report


def run(args: list[str]) -> int:
    code = dbt("build", *args)
    lines = report.house_failures()
    if lines:
        print()
        for line in lines:
            print(line)
    return code


def nightly(args: list[str]) -> int:
    record = ledger.Run("nightly")
    code = dbt("build", "--exclude", "resource_type:seed", *args)
    lines = report.house_failures()
    for line in ([""] + lines) if lines else []:
        print(line)
    record.finish(code == 0, "dbt build" + (f" {' '.join(args)}" if args else "") +
                  ("" if code == 0 else f": exit {code}" + (f"; {lines[0]}" if lines else "")))
    return code
