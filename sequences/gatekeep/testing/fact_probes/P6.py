"""P6: Postgres delivers NOTIFY at commit, only to sessions listening then (the environment's
Postgres 17.12 and initdb; three builder sessions through the grader venv's psycopg in the agent
image)."""
import json

from _stack import Stack, report

SCRIPT = r"""
import json, time
import psycopg
early = psycopg.connect(autocommit=True)
sender = psycopg.connect(autocommit=True)
late = psycopg.connect(autocommit=True)
early.execute("LISTEN gk_config")

def drain(c, wait):
    return [n.payload for n in c.notifies(timeout=wait, stop_after=10)]

out = {}
# A committed NOTIFY: nothing reaches the listener before the commit, one delivery after it.
with sender.transaction():
    sender.execute("NOTIFY gk_config, 'committed'")
    out["before_commit"] = drain(early, 0.5)
out["after_commit"] = drain(early, 1.0)
# A rolled-back NOTIFY: never delivered.
try:
    with sender.transaction():
        sender.execute("NOTIFY gk_config, 'rolled-back'")
        raise RuntimeError("roll back")
except RuntimeError:
    pass
out["after_rollback"] = drain(early, 1.0)
# A session that starts listening after a commit does not get that notification.
sender.execute("NOTIFY gk_config, 'old'")
time.sleep(0.3)
late.execute("LISTEN gk_config")
out["late_listener"] = drain(late, 1.0)
out["early_listener_old"] = drain(early, 1.0)
print(json.dumps(out))
"""

with Stack() as s:
    out = json.loads(s.python(SCRIPT).stdout)
    lines = "\n".join(f"{k}: {v}" for k, v in out.items())
    holds = (out["before_commit"] == [] and out["after_commit"] == ["committed"] and out["after_rollback"] == []
             and out["late_listener"] == [] and out["early_listener_old"] == ["old"])
    report("P6", holds, lines)
