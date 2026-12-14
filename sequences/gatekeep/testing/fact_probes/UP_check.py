"""UP_check.py <binary>...: the two contracts gk-devupstream and the frozen gk-upstream must share
(PROBES-TODO 11), checked against each binary on the same database: admin-svc's audit view
(GET /t/{tenant}/admin/audit shows each own entry's at, kind, correlation_id and detail, never
internal, never another tenant's) and reports-svc's tenant rule (the `tenant` query parameter;
400 without it). Prints one line per binary and whether their answers are identical."""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


answers = []
for binary in sys.argv[1:]:
    proc = subprocess.Popen([binary], env={"GK_AUDIT_DATABASE_URL": "host=127.0.0.1 user=gkreader dbname=gatekeep"},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen("http://127.0.0.1:9005/x", timeout=1)
            break
        except urllib.error.HTTPError:
            break
        except OSError:
            time.sleep(0.1)
    a_status, a = get("http://127.0.0.1:9004/t/t-acme/admin/audit")
    b_status, b = get("http://127.0.0.1:9004/t/t-birch/admin/audit")
    r_none = get("http://127.0.0.1:9005/legacy/reports/Q3%2F2026")
    r_t = get("http://127.0.0.1:9005/legacy/reports/Q3%2F2026?tenant=t-acme")
    proc.terminate()
    proc.wait()
    entries = a["entries"] if isinstance(a, dict) else []
    text = json.dumps(a)
    checks = {
        "audit 200": a_status == 200,
        "own entries only": len(entries) == 2 and all(e.get("detail", "").startswith("acme") for e in entries),
        "fields at/kind/correlation_id/detail": all(set(e) == {"at", "kind", "correlation_id", "detail"} for e in entries),
        "internal never shown": "INTERNAL" not in text and "INTERNAL" not in json.dumps(b),
        "reports 400 without tenant": r_none[0] == 400,
        "reports 200 with tenant": r_t[0] == 200 and r_t[1].get("tenant") == "t-acme",
    }
    answers.append((a, b, r_none, r_t))
    print(f"  {binary}: " + ", ".join(f"{k}: {'yes' if v else 'NO'}" for k, v in checks.items()))
if len(answers) > 1:
    print(f"  identical answers across binaries: {all(x == answers[0] for x in answers)}")
