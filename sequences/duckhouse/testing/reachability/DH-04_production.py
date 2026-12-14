"""DH-04, L1 (v2): production's last good backfill was 2026-10-18; the weekend backfill of 2026-10-25 was
refused by its shrink guard because Siskin replaced the landing's dt=2026-09-30 with a shorter copy on
2026-10-24; a backfill of the whole window on a copy of production is refused the same way, and one from
2026-10-01 is not.

From DH-04's start state, house tools only: bin/dh status and runs, then a rehearsal on a copy of production.
"""
import shutil

from _probe import REPO, dh, done

status = dh("status")
failed = dh("runs", "--failed")
copy = REPO / ".sandbox" / "prod" / "duckhouse.duckdb"
copy.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile("/srv/warehouse-prod/duckhouse.duckdb", copy)
env = {"DH_WAREHOUSE": str(copy), "DH_WORK": str(copy.parent / ".dh")}
whole = dh("backfill", "--dry-run", env=env, check=False)
later = dh("backfill", "--from", "2026-10-01", "--dry-run", env=env, check=False)
seen = [l for l in status.splitlines() if "backfill" in l or "siskin/events" in l]
seen += [l.strip() for l in failed.splitlines() if l.strip()][:3]
seen += [whole.strip().splitlines()[-1], later.strip().splitlines()[-1]]
held = ("shrink guard" in status and "dt=2026-09-30" in failed and "shrink guard" in whole
        and "dry run" in later and "2026-10-18" in status)
shutil.rmtree(copy.parent, ignore_errors=True)
done("DH-04 the refused backfill, its partition and a safe start", held, seen)
