"""Tables: claims, policies, review tasks, payouts, the audit trail and the simulators' tables."""

import support

ORDER = 10


def deploy() -> None:
    support.ensure_table("claims", "claim_id")
    support.ensure_table("policies", "policy_id")
    support.ensure_table("review_tasks", "claim_id", sort="task_no", sort_type="N")
    support.ensure_table("payouts", "payout_id", indexes=[{"name": "by_claim", "key": "claim_id"}])
    support.ensure_table("claim_audit", "claim_id", sort="seq")
    # The bank's ledger and the settings of the two simulators (docs/runbooks/simulators.md).
    support.ensure_table("bank_transfers", "transfer_id")
    support.ensure_table("sim_bank_accounts", "account")
    support.ensure_table("sim_fraud_signals", "policy_id")
    support.log("tables ready")
