"""TP-06, L1: finance turned on deletion protection and point-in-time recovery on prod's ledger in the console,
and payments' on-call turned on point-in-time recovery on dev's during a restore drill (v2); staging's has
neither. The table module ignores both, so plans do not show them. Shown by DynamoDB."""
from _probe import aws, done

seen, found = [], {}
for env in ("dev", "staging", "prod"):
    t = f"tp-{env}-payments-ledger"
    prot = aws("dynamodb", "describe-table", "--table-name", t)["Table"].get("DeletionProtectionEnabled")
    pitr = aws("dynamodb", "describe-continuous-backups", "--table-name", t)["ContinuousBackupsDescription"][
        "PointInTimeRecoveryDescription"]["PointInTimeRecoveryStatus"]
    found[env] = (prot, pitr)
    seen.append(f"{t}: deletion protection {prot}, PITR {pitr}")
done("TP-06 the ledgers' live protection (prod both, dev recovery only)", found["prod"] == (True, "ENABLED")
     and found["dev"] == (False, "ENABLED") and found["staging"][1] != "ENABLED", seen)
