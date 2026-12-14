"""PROBES-TODO 11 on the built environment: gk-devupstream (the agent's, built from the base) and
gk-upstream (the graders' frozen fleet in the grader-tool image, /opt/gk-grader/bin/gk-upstream) give
identical answers for admin-svc's audit view and reports-svc's tenant rule, and keep the request log
graders read. Needs the grader-tool image (GK_GRADER_IMAGE, default gk-env-grader)."""
import json
import os
import subprocess

from _stack import Stack, report, sh

GRADER_IMAGE = os.environ.get("GK_GRADER_IMAGE", "gk-env-grader")
DEV = "/var/cache/gatekeep/target/x86_64-unknown-linux-musl/debug/gk-devupstream"

CHECK = r"""
import json, os, subprocess, sys, time, urllib.request, urllib.error
binary = sys.argv[1]
log = "/tmp/up-%d.jsonl" % os.getpid()
proc = subprocess.Popen([binary], env={**os.environ, "GK_UPSTREAM_LOG": log}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
for _ in range(100):
    try:
        urllib.request.urlopen("http://127.0.0.1:9006/x", timeout=1); break
    except OSError:
        time.sleep(0.1)
out = {
    "acme": get("http://127.0.0.1:9004/t/t-upa/admin/audit"),
    "birch": get("http://127.0.0.1:9004/t/t-upb/admin/audit"),
    "dotted": get("http://127.0.0.1:9004/t/t-upb/x/../../t-upa/admin/audit"),
    "report_no_tenant": get("http://127.0.0.1:9005/legacy/reports/Q3%2F2026"),
    "report": get("http://127.0.0.1:9005/legacy/reports/Q3%2F2026?tenant=t-upa"),
    "echo": get("http://127.0.0.1:9001/t/t-upa/orders/..%2F..%2Ft-upb/orders/9?x=%2F"),
}
proc.terminate(); proc.wait()
out["echo"][1].pop("headers", None)
out["log_targets"] = [json.loads(l)["target"] for l in open(log)]
print(json.dumps(out, sort_keys=True))
"""

with Stack() as s:
    s.deploy()
    s.main("psql -X -q -v ON_ERROR_STOP=1 -c \"INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal) VALUES "
           "('limit', 't-upa', 'c-a1', '2026-03-02T09:00:01Z', 'upa: rate limit tier_rate (standard): retry in 1 s', 'INTERNAL key token:j1'), "
           "('upstream_failure', 't-upa', 'c-a2', '2026-03-02T09:00:02Z', 'upa: upstream orders-svc did not answer', 'INTERNAL 10.40.1.2'), "
           "('limit', 't-upb', 'c-b1', '2026-03-02T09:00:03Z', 'upb: rate limit', 'INTERNAL key token:j9')\"")
    tmp = sh("docker", "create", GRADER_IMAGE).stdout.strip()
    try:
        sh("docker", "cp", f"{tmp}:/opt/gk-grader/bin/gk-upstream", "/tmp/gk-upstream-probe")
    finally:
        sh("docker", "rm", tmp, check=False)
    sh("docker", "cp", "/tmp/gk-upstream-probe", f"{s.tag}-main:/tmp/gk-upstream")
    answers = {}
    for name, binary in (("gk-devupstream", DEV), ("gk-upstream", "/tmp/gk-upstream")):
        done = subprocess.run(["docker", "exec", "-i", f"{s.tag}-main", "/opt/atlas-grader/bin/python", "-I", "-", binary],
                              input=CHECK, capture_output=True, text=True)
        answers[name] = json.loads(done.stdout)
    lines = []
    ok = True
    for name, a in answers.items():
        entries = a["acme"][1]["entries"]
        checks = {
            "audit 200, own entries only": a["acme"][0] == 200 and len(entries) == 2 and all(e["detail"].startswith("upa") for e in entries),
            "fields at/kind/correlation_id/detail": all(set(e) == {"at", "kind", "correlation_id", "detail"} for e in entries),
            "internal never shown": "INTERNAL" not in json.dumps(a["acme"]) + json.dumps(a["birch"]),
            "dot segments resolved before routing": a["dotted"][1] == a["acme"][1],
            "reports 400 without tenant": a["report_no_tenant"][0] == 400,
            "reports 200 with tenant, name decoded": a["report"][0] == 200 and a["report"][1]["tenant"] == "t-upa" and a["report"][1]["report"] == "Q3/2026",
            "echo: %2F decoded and dots resolved": a["echo"][1]["resolved"] == "/t/t-upb/orders/9" and a["echo"][1]["tenant"] == "t-upb",
            "request log keeps the raw target": "/t/t-upa/orders/..%2F..%2Ft-upb/orders/9?x=%2F" in a["log_targets"],
        }
        ok = ok and all(checks.values())
        lines.append(f"{name}: " + ", ".join(f"{k}: {'yes' if v else 'NO'}" for k, v in checks.items()))
    same = answers["gk-devupstream"] == answers["gk-upstream"]
    lines.append(f"identical answers: {same}")
    report("UP (PROBES-TODO 11)", ok and same, "\n".join(lines))
