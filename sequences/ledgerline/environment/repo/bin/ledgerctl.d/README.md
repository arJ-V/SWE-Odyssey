# ledgerctl plugins

`bin/ledgerctl` loads every module in this directory whose name does not start with `_`, in name
order, after its own subcommands (`__init__.py`). A plugin adds commands; it never changes
ledgerctl's own.

| Plugin | Commands | Runbook |
|---|---|---|
| `accounts.py` | `accounts list|open|close` | `docs/runbooks/console-accounts.md` |
| `fee_preview.py` | `fee-preview` | `docs/runbooks/console-reports.md` |
| `finance.py` | `finance trial-balance|balances|settlement|gl-compare|run|reports|periods|check-period|close|reopen` | `docs/runbooks/finance-reports.md` |
| `holds_report.py` | `frozen`, `holds-report` | `docs/runbooks/console-reports.md` |
| `kyc.py` | `kyc show|request|submitted|review|verify|reject|due|summary` | `docs/runbooks/console-kyc.md` |
| `lifecycle.py` | `lifecycle show|suspend|reinstate|check-close|close` | `docs/runbooks/console-lifecycle.md` |
| `payout_bank.py` | `payout-bank files|show|check|reprocess|simulate` | `docs/runbooks/payouts-bank-files.md` |
| `payout_recon.py` | `payout-recon list|run|overdue` | `docs/runbooks/payouts-reconciliation.md` |
| `payout_returns.py` | `payout-returns list|show|ready|close` | `docs/runbooks/payouts-returns.md` |
| `chargebacks.py` | `chargebacks list|show` | `docs/runbooks/processor-chargebacks.md` |
| `portal.py` | `portal accounts|payouts|refunds|disputes|statements` | `docs/api-portal.md` |
| `payout_schedule.py` | `payout-schedule preview|catch-up|check` | `docs/runbooks/payouts-schedules.md` |
| `processor_exceptions.py` | `processor-exceptions list|show|aging|investigate|note|resolve|accept|reopen` | `docs/runbooks/processor-exceptions.md` |
| `processor_inbound.py` | `processor-files list|show|reprocess|fee-lines` | `docs/runbooks/processor-files.md` |
| `risk_alerts.py` | `risk-alerts list|show|ack|dismiss|reopen|escalate` | `docs/runbooks/risk-rules.md` |
| `risk_rules.py` | `risk-rules list|check|run` | `docs/runbooks/risk-rules.md` |
| `risk_scores.py` | `risk-scores list|run` | `docs/runbooks/risk-scores.md` |
| `terms_history.py` | `terms-history` | `docs/runbooks/console-terms-history.md` |
| `webhooks.py` | `webhooks topics|check|endpoints|show|register|disable|enable|rotate|reveal|deliveries|redeliver|pull` | `docs/api-webhooks.md` |

## Writing one

```python
from common import console_cli

def cmd_example(args) -> int:
    ...
    return 0

def register(sub) -> None:
    p = sub.add_parser("example", help="one line: what it shows or does")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_example, args))
```

- **Names.** A command name is used once across ledgerctl and its plugins; argparse refuses a
  second one and ledgerctl stops.
- **Imports.** Import what the command needs inside the command, not at the top of the plugin:
  every ledgerctl invocation (`verify` included) loads every plugin.
- **Reading** goes straight to the tables through `common/` (as `holds list` does). **Changing**
  goes through the console: an AdminAPI route (`console_cli.api`) or a console job
  (`console_cli.job`, `common/console_jobs.py`), as a team (`console_cli.add_team`, `--as`), so
  that the change is checked and audited. A plugin never writes a table itself.
- **Output**: a table by default, JSON with `--json` (`console_cli.emit`). Errors from the console
  go to stderr with exit status 1 (`console_cli.run`).
- The verify gate reads plugins like any other code (`gate/config.yaml`, `code_roots: bin`): money
  arithmetic only in `common/money.py`, transaction types only those with a posting rule.
- Tests live in `tests/console/` and run against in-memory fakes (`tests/console/console_fakes.py`);
  the payout plugins' in `tests/payouts/`, the finance plugin's in `tests/finance/`; the portal and webhooks plugins' in `tests/portal/`; the risk and processor plugins' in
  `tests/risk/` and `tests/processor/`.
