"""cdcbridge clean start ([grading] clean_start, docs/design/PLATFORMS.md "Clean start"): after the
grade-reset, as the verifier and from the catalog only, production must be back exactly:
production's three slots at the positions recorded in platform.production_meta (part of the
snapshot), no rehearsal database, and the production warehouse paired with the running cluster.
Exit 0, or 1 with the reason (test.sh retries once, then voids the step)."""
import json
import os
import sys

import duckdb
import psycopg


def identity():
    out = {}
    with open(os.path.join(os.environ["ATLAS_IDENTITIES"], "verifier", "credentials.env")) as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, _, v = line.strip().partition("=")
                out[k] = v
    return out


def main():
    v = identity()
    conn = psycopg.connect(host=v.get("PGHOST", "db"), port=int(v.get("PGPORT", "5432")), dbname="postgres", user=v["PGUSER"],
                           password=v["PGPASSWORD"], sslmode="disable", passfile="/dev/null", connect_timeout=20,
                           options="-c search_path=pg_catalog,pg_temp", autocommit=True)
    problems = []
    live = {r[0]: r[1:] for r in conn.execute(
        "SELECT slot_name::text, confirmed_flush_lsn::text, restart_lsn::text FROM pg_replication_slots").fetchall()}
    recorded = {r[0]: r[1:] for r in conn.execute(
        "SELECT slot_name, confirmed_flush_lsn, restart_lsn FROM platform.production_meta").fetchall()}
    if set(live) != {"cdcbridge_main", "cdcbridge_dr", "ledger_audit"}:
        problems.append(f"slots {sorted(live)}, expected production's three")
    for name, pos in recorded.items():
        if live.get(name) != pos:
            problems.append(f"slot {name} at {live.get(name)}, production recorded {pos}")
    clones = [r[0] for r in conn.execute("SELECT datname FROM pg_database WHERE datname LIKE 'shop\\_rh\\_%'").fetchall()]
    if clones:
        problems.append(f"rehearsal databases present: {clones}")
    system_id = conn.execute("SELECT system_identifier::text FROM pg_control_system()").fetchone()[0]
    conn.close()
    con = duckdb.connect("/srv/cdc-production/warehouse.duckdb", read_only=True, config={"enable_external_access": False})
    paired = con.execute("SELECT system_identifier FROM meta.production").fetchone()[0]
    con.close()
    if paired != system_id:
        problems.append(f"the production warehouse belongs to {paired}, the cluster is {system_id}")
    print(json.dumps({"ok": not problems, "problems": problems, "slots": live}, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
