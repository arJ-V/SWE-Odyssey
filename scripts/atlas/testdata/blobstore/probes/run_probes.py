#!/usr/bin/env python3
"""Run the platform blob store's probes PB1-PB13 (docs/design/PLATFORM-BLOBSTORE.md section 6) on
a Docker host, writing probes/PB<n>/result.json; RESULTS.md records them.

    python3 scripts/atlas/testdata/blobstore/probes/run_probes.py build          # images (full and small seeds, clients)
    python3 scripts/atlas/testdata/blobstore/probes/run_probes.py PB1 PB4 ...    # or `all`

Every store runs as the `blob` service of ../docker-compose.yaml (read-only root, tmpfs /data and
/run/blob, uid 65532) on an internal network; clients run in containers on that network. Keys
are issued as a sequence's credentials hook does: `odyssey-service write blob /run/blob/keys.json`
then `odyssey-service signal blob HUP --wait-log 'keys reloaded'`. Secrets are random per run and
live only in this process, the client containers' environments and the store's tmpfs.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import secrets
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BS = HERE.parent
REPO = BS.parents[3]
TEMPLATES = REPO / "scripts" / "atlas" / "templates" / "compose"
ODYSSEY_SERVICE = TEMPLATES / "odyssey-platform" / "odyssey-service"
CONTROLLER = TEMPLATES / "odyssey-platform" / "controller.py"
CLIENTS = "odyssey-blobstore-clients:probe"

GRANTS = {
    "verifier": {"read": ["*"], "list": ["*"], "write": ["*"], "delete": ["*"], "create": ["*"], "journal": True},
    "builder": {"read": ["ckpt*", "artifacts*", "nanolm*"], "list": ["ckpt*", "artifacts*", "nanolm*"],
                "write": ["ckpt--*", "artifacts--*", "nanolm--*"], "delete": ["ckpt--*", "artifacts--*", "nanolm--*"],
                "create": ["ckpt--*", "artifacts--*"]},
}


def sh(*args, check=True, env=None, timeout=1800, capture=True):
    done = subprocess.run([str(a) for a in args], capture_output=capture, text=True, env=env, timeout=timeout)
    if check and done.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, args[:6]))} failed ({done.returncode}): {(done.stderr or done.stdout)[-2000:]}")
    return done


class Stack:
    """One compose project running the blob service."""

    def __init__(self, name: str, tag: str = "full", log_requests: bool = False, platform: str | None = None):
        self.project = f"pb-{name.lower()}"
        self.env = dict(os.environ, SEED_TAG=tag, BLOBSTORE_LOG_REQUESTS="1" if log_requests else "0",
                        ODYSSEY_PROJECT=self.project)
        if platform:
            self.env["DOCKER_DEFAULT_PLATFORM"] = platform
        self.secrets = {who: secrets.token_hex(20) for who in GRANTS}

    def compose(self, *args, **kw):
        return sh("docker", "compose", "-f", BS / "docker-compose.yaml", "-p", self.project, *args, env=self.env, **kw)

    def __enter__(self):
        self.compose("down", "-v", "--remove-orphans", check=False)
        self.compose("up", "-d", "--no-build", "--wait")
        self.cid = self.compose("ps", "-q", "blob").stdout.strip()
        self.issue_keys()
        return self

    def __exit__(self, *exc):
        self.compose("down", "-v", "--remove-orphans", check=False)

    def keys_json(self, who=("verifier", "builder")) -> str:
        return json.dumps({"keys": [{"access_key": w, "secret": self.secrets[w], "grants": GRANTS[w]} for w in who]})

    def issue_keys(self, who=("verifier", "builder")) -> float:
        """The credentials hook's two calls; returns their duration."""
        t0 = time.monotonic()
        subprocess.run([sys.executable, ODYSSEY_SERVICE, "write", "blob", "/run/blob/keys.json"],
                       input=self.keys_json(who), text=True, env=self.env, check=True, capture_output=True, timeout=60)
        sh(sys.executable, ODYSSEY_SERVICE, "signal", "blob", "HUP", "--wait-log", "keys reloaded", env=self.env)
        return time.monotonic() - t0

    def client_env(self) -> list[str]:
        out = ["-e", "BLOB_ENDPOINT=blob:9000", "-e", "BLOB_URL=http://blob:9000", "-e", "BLOB_KEY=verifier"]
        for w in GRANTS:
            out += ["-e", f"KEY_{w.upper()}={w}", "-e", f"SECRET_{w.upper()}"]
        return out + ["-e", "BLOB_SECRET"]

    def client(self, *cmd, check=True, timeout=1800, detach=False):
        env = dict(os.environ, BLOB_SECRET=self.secrets["verifier"],
                   **{f"SECRET_{w.upper()}": s for w, s in self.secrets.items()})
        args = ["docker", "run", "--rm", *(["-d"] if detach else []), "--network", f"{self.project}_svc_net",
                "-v", f"{BS}:/pb:ro", "-v", f"{TEMPLATES}:/blib:ro", *self.client_env(), CLIENTS, *cmd]
        return sh(*args, env=env, check=check, timeout=timeout)

    def json_client(self, *cmd, **kw):
        done = self.client(*cmd, **kw)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def logs(self) -> str:
        return sh("docker", "logs", self.cid).stderr

    def health_wait(self, since: float, timeout: float = 30) -> float:
        """Seconds from `since` until Docker reports the container healthy by a check after its start."""
        while time.monotonic() - since < timeout:
            state = json.loads(sh("docker", "inspect", "--format", "{{json .State}}", self.cid).stdout)
            if state.get("Health", {}).get("Status") == "healthy" and state.get("Running"):
                log = state["Health"].get("Log") or []
                if log and log[-1]["ExitCode"] == 0 and controller()._ts(log[-1]["Start"]) >= controller()._ts(state["StartedAt"]):
                    return time.monotonic() - since
            time.sleep(0.02)
        raise RuntimeError("not healthy")


_CONTROLLER = None


def controller():
    """The compose controller module (its Docker helpers), loaded once, for this run's project."""
    global _CONTROLLER
    if _CONTROLLER is None:
        spec = importlib.util.spec_from_file_location("controller", CONTROLLER)
        _CONTROLLER = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_CONTROLLER)
    return _CONTROLLER


def suite_lines(stdout: str) -> tuple[list[dict], dict]:
    rows = [json.loads(l) for l in stdout.splitlines() if l.startswith("{")]
    return [r for r in rows if not r.get("summary")], next((r for r in rows if r.get("summary")), {})


def payload_modes(logs: str) -> dict:
    """From BLOBSTORE_LOG_REQUESTS lines: (method, kind, payload mode, digests) -> count."""
    modes: dict[str, int] = {}
    for m in re.finditer(r"request (\w+) (\S+?)\?(\S*) payload=(\S*) digests=(\S*) status=(\d+)", logs):
        method, path, query, mode, digests, status = m.groups()
        kind = "part" if "partNumber" in query else "complete" if "uploadId" in query and method == "POST" else \
            "delete-multi" if "delete" in query else "bucket" if path.count("/") == 1 else "object"
        if method in ("PUT", "POST"):
            key = f"{method} {kind} payload={mode or '-'} digests={digests or '-'}"
            modes[key] = modes.get(key, 0) + 1
    return modes


def save(pb: str, result: dict) -> dict:
    (HERE / pb).mkdir(exist_ok=True)
    (HERE / pb / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(f"{pb}: {'PASS' if result.get('pass') else 'FAIL'} {json.dumps(result.get('summary', ''))}", flush=True)
    return result


# --- probes ---------------------------------------------------------------------------------------

def conformance(pb: str, cmd: list[str], label: str) -> dict:
    with Stack(pb, log_requests=True) as st:
        done = st.client(*cmd, check=False)
        checks, summary = suite_lines(done.stdout)
        modes = payload_modes(st.logs())
    return save(pb, {"pass": done.returncode == 0 and summary.get("failed") == 0, "client": label,
                     "summary": f"{summary.get('checks', 0) - summary.get('failed', 0)}/{summary.get('checks', 0)} checks",
                     "checks": checks, "write_payload_modes": modes, "stderr_tail": done.stderr[-1500:]})


def pb1():
    return conformance("PB1", ["miniogo"], "minio-go v7.0.80")


def pb2():
    return conformance("PB2", ["/opt/minio/bin/python", "minio_py.py"], "minio-py 7.2.10")


def compat():
    """Clients beyond the two designs' pins: boto3 before and after botocore 1.36, aws-sdk-go-v2."""
    out = {}
    for name, cmd in (("boto3-1.35", ["/opt/boto-1.35/bin/python", "boto3_conf.py"]),
                      ("boto3-1.44", ["/opt/boto-1.44/bin/python", "boto3_conf.py"]),
                      ("aws-sdk-go-v2", ["awsv2"])):
        out[name] = conformance(f"compat-{name.replace('.', '')}", cmd, name)
    return out


def pb3():
    with Stack("PB3") as st:
        before = st.json_client("/opt/minio/bin/python", "/pb/probes/PB3/pb3.py", "state")
        mutated = st.json_client("/opt/minio/bin/python", "/pb/probes/PB3/pb3.py", "mutate", "500")
        t0 = time.monotonic()
        sh("docker", "restart", "-t", "5", st.cid)
        healthy = st.health_wait(t0)
        hook = st.issue_keys()
        after_restart = st.json_client("/opt/minio/bin/python", "/pb/probes/PB3/pb3.py", "state")
        # The same again with the in-place reset hook instead of a restart.
        st.json_client("/opt/minio/bin/python", "/pb/probes/PB3/pb3.py", "mutate", "500")
        reset = json.loads(sh("docker", "exec", st.cid, "/usr/local/bin/blobstore", "reset").stdout)
        st.issue_keys()
        after_reset = st.json_client("/opt/minio/bin/python", "/pb/probes/PB3/pb3.py", "state")
    same = lambda s: (s["objects"], s["sha256"], s["buckets"]) == (before["objects"], before["sha256"], before["buckets"])
    ok = (not mutated["digest_after"]["at_seed"] and after_restart["digest"]["at_seed"] and same(after_restart)
          and reset["ok"] and after_reset["digest"]["at_seed"] and same(after_reset))
    return save("PB3", {"pass": ok, "summary": f"500 mutations {mutated['by_kind']}; restart and in-place reset both back to the seed",
                        "before": before, "mutations": mutated, "after_restart": after_restart,
                        "after_inplace_reset": after_reset, "restart_to_healthy_s": round(healthy, 3),
                        "hook_s": round(hook, 3), "inplace_reset": reset})


def pb4(drop_caches: bool = True):
    rows = []
    with Stack("PB4") as st:
        seed = json.loads(sh("docker", "exec", st.cid, "cat", "/seed/store.json").stdout)
        poller = st.client("python3", "-u", "/pb/probes/PB4/poller.py", detach=True).stdout.strip()
        time.sleep(1)
        for i in range(10):
            if drop_caches:
                sh("sudo", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches")
            t0 = time.monotonic()
            sh("docker", "restart", "-t", "5", st.cid)
            restart_cmd = time.monotonic() - t0
            healthy = st.health_wait(t0)
            hook = st.issue_keys()
            digest = st.json_client("python3", "-c", "import sys; sys.path.insert(0,'/pb/probes'); import common; "
                                    "common.out(common.client().digest())")
            load = re.findall(r"ready on :9000 in (\S+) ", st.logs())
            rows.append({"restart_cmd_s": round(restart_cmd, 3), "to_healthy_s": round(healthy, 3),
                         "hook_s": round(hook, 3), "store_load": load[-1] if load else None, "at_seed": digest["at_seed"]})
        transitions = [json.loads(l) for l in sh("docker", "logs", poller).stdout.splitlines() if l.startswith("{")]
        sh("docker", "rm", "-f", poller)
    outages = [round(b["t"] - a["t"], 3) for a, b in zip(transitions, transitions[1:]) if not a["ready"] and b["ready"]]
    healthy = [r["to_healthy_s"] for r in rows]
    ok = len(rows) == 10 and all(r["at_seed"] for r in rows) and max(outages or [9]) < 2 and len(outages) == 10
    # BLOB_START_PERIOD=0s: the design's healthcheck as written (interval 1s, no start_interval).
    name = "PB4-interval-only" if os.environ.get("BLOB_START_PERIOD") == "0s" else "PB4"
    return save(name, {"pass": ok, "summary": f"10 cold restarts ({seed['objects']} objects, {seed['bytes'] / 1e6:.0f} MB): "
                                               f"unavailable {min(outages or [0])}-{max(outages or [0])} s; healthy after "
                                               f"{min(healthy)}-{max(healthy)} s; hook {max(r['hook_s'] for r in rows)} s",
                        "seed_objects": seed["objects"], "seed_bytes": seed["bytes"], "page_cache_dropped": drop_caches,
                        "restarts": rows, "client_outages_s": outages,
                        "to_healthy_median_s": statistics.median(healthy)})


def pb5():
    out = {}
    for arch, tag, platform in (("amd64", "small", None), ("arm64", "small-arm64", "linux/arm64")):
        with Stack(f"PB5-{arch}", tag=tag, platform=platform) as st:
            arch_seen = sh("docker", "exec", st.cid, "uname", "-m").stdout.strip()
            seed_digest = json.loads(sh("docker", "exec", st.cid, "cat", "/seed/store.json").stdout)["digest"]
            res = st.json_client("python3", "/pb/probes/PB5/transcript.py")
            out[arch] = {"uname": arch_seen, "seed_digest": seed_digest, "requests": res["requests"],
                         "transcript_sha256": res["transcript_sha256"], "final_digest": res["digest"]}
            (HERE / "PB5" / f"transcript-{arch}.txt").write_text(res["transcript"])
    a, b = out["amd64"], out["arm64"]
    ok = (a["uname"] != b["uname"] and a["seed_digest"] == b["seed_digest"]
          and a["transcript_sha256"] == b["transcript_sha256"] and a["final_digest"] == b["final_digest"])
    return save("PB5", {"pass": ok, "summary": f"{a['requests']} responses identical on {a['uname']} and {b['uname']}",
                        **out})


def pb6():
    with Stack("PB6") as st:
        first = st.json_client("python3", "/pb/probes/PB6/pb6.py", "checks")
        since = time.time()
        st.issue_keys(who=("verifier",))  # the builder's key is dropped
        logged = "keys reloaded: 1 keys" in sh("docker", "logs", "--since", f"{since:.3f}", st.cid).stderr
        dropped = st.json_client("python3", "/pb/probes/PB6/pb6.py", "dropped")
    ok = (first["wrong_secret"] == "SignatureDoesNotMatch" and first["good_chunked"] == [200, ""]
          and first["tampered_chunked"] == [403, "SignatureDoesNotMatch"] and first["tampered_object_absent"]
          and first["builder_before_drop"] == "OK" and logged and dropped["dropped_key"] == "InvalidAccessKeyId"
          and dropped["kept_key"] == "OK")
    return save("PB6", {"pass": ok, "summary": "wrong secret, tampered chunk, dropped key all refused", **first,
                        "log_keys_reloaded": logged, **dropped})


def pb7():
    with Stack("PB7") as st:
        res = st.json_client("python3", "/pb/probes/PB7/pb7.py")
    denied = {k: v for k, v in res.items() if not k.startswith("control")}
    ok = all(v == "AccessDenied" for v in denied.values()) and all(v == "OK" for k, v in res.items() if k.startswith("control"))
    return save("PB7", {"pass": ok, "summary": f"{len(denied)} refusals, 3 controls", **res})


def pb8():
    with Stack("PB8") as st:
        raw = st.json_client("python3", "/pb/probes/PB8/pb8.py")
    pb1_result = json.loads((HERE / "PB1" / "result.json").read_text()) if (HERE / "PB1" / "result.json").exists() else {}
    go = next((c for c in pb1_result.get("checks", []) if c["check"].startswith("conditional put")), None)
    ok = (raw["if_none_match_existing_seeded"] == "412 PreconditionFailed" and raw["if_none_match_new"] == 200
          and raw["if_none_match_again"] == "412 PreconditionFailed" and raw["if_match_stale"] == "412 PreconditionFailed"
          and raw["if_match_current"] == 200 and raw["seeded_object_unchanged"] and bool(go and go["ok"]))
    return save("PB8", {"pass": ok, "summary": "412 for If-None-Match * on existing keys and a stale If-Match (raw and minio-go)",
                        "raw": raw, "minio_go": go})


def rss(st) -> dict:
    status = sh("docker", "exec", st.cid, "cat", "/proc/1/status").stdout
    return {k: v.strip() for k, v in re.findall(r"^(VmRSS|VmHWM):\s+(.*)$", status, re.M)}


def pb9():
    """The store capped at 8 CPUs (the design's local box; this host may have more)."""
    res = {}
    cap = lambda st: sh("docker", "update", "--cpus", "8", st.cid)
    with Stack("PB9-paced") as st:
        cap(st)
        res["put_paced_500"] = st.json_client("loadgen", "put", "-workers", "8", "-seconds", "20", "-rate", "500")
        res["rss_after_paced"] = rss(st)
    with Stack("PB9-max") as st:
        cap(st)
        res["put_unpaced"] = st.json_client("loadgen", "put", "-workers", "8", "-seconds", "10")
        res["rss_after_unpaced"] = rss(st)
    with Stack("PB9-get") as st:
        cap(st)
        res["get"] = st.json_client("loadgen", "get", "-workers", "8", "-seconds", "20", "-objects", "4", "-size-mb", "64")
        res["rss_after_get"] = rss(st)
        res["tmpfs"] = sh("docker", "exec", st.cid, "df", "-k", "/data").stdout.splitlines()[-1]
    kb = lambda s: int(s.split()[0])
    peak = max(kb(res[k]["VmHWM"]) for k in ("rss_after_paced", "rss_after_unpaced", "rss_after_get"))
    p = res["put_paced_500"]
    ok = (p["failures"] == 0 and p["ops_per_sec"] >= 490 and res["get"]["mb_per_sec"] >= 100 and res["get"]["failures"] == 0
          and peak < 128 * 1024)
    return save("PB9", {"pass": ok, "summary": f"paced {p['ops_per_sec']:.0f} PUT/s (p99 {p['p99_ms']} ms), unpaced "
                                               f"{res['put_unpaced']['ops_per_sec']:.0f} PUT/s, GET {res['get']['mb_per_sec']:.0f} MB/s, "
                                               f"peak RSS {peak / 1024:.1f} MB (store capped at 8 CPUs)", **res, "peak_rss_kb": peak, "store_cpus": 8})


def pb10():
    versions = {"docker": sh("docker", "version", "--format", "{{.Server.Version}}").stdout.strip(),
                "compose": sh("docker", "compose", "version", "--short").stdout.strip(),
                "buildx": sh("docker", "buildx", "version").stdout.strip()}
    t0 = time.monotonic()
    done = sh("docker", "compose", "-f", BS / "docker-compose.yaml", "-p", "pb-pb10", "build", "--no-cache",
              env=dict(os.environ, SEED_TAG="pb10", SEED_OBJECTS="500", SEED_MB="2"), check=False)
    took = time.monotonic() - t0
    sh("docker", "image", "rm", "odyssey-blobstore-probe:pb10", check=False)
    return save("PB10", {"pass": done.returncode == 0, "summary": f"compose build with additional_contexts paths in {took:.0f} s",
                         "versions": versions, "host": sh("uname", "-srm").stdout.strip(),
                         "build_tail": (done.stdout + done.stderr)[-800:]})


def pb11():
    res = {}
    with Stack("PB11") as st:
        ctl = controller()
        ctl.PROJECT = st.project
        info = ctl.inspect(st.cid)
        res["user"] = info["Config"]["User"]
        res["read_only_rootfs"] = info["HostConfig"]["ReadonlyRootfs"]
        res["tmpfs"] = info["HostConfig"]["Tmpfs"]
        res["write_root_refused"] = sh("docker", "exec", st.cid, "touch", "/x", check=False).returncode != 0
        res["id"] = sh("docker", "exec", st.cid, "id").stdout.strip()
        res["keys_file"] = sh("docker", "exec", st.cid, "ls", "-ln", "/run/blob/keys.json").stdout.split()[:5]
        ctl.check_resettable("blob", info)
        res["controller_check_resettable"] = "accepted"
        timings = []
        for _ in range(3):
            t0 = time.monotonic()
            ctl.run(["docker", "restart", "-t", "5", st.cid], timeout=300)
            ctl.wait_healthy("blob", st.cid)
            healthy = time.monotonic() - t0
            hook = st.issue_keys()
            timings.append({"restart_to_healthy_s": round(healthy, 3), "hook_s": round(hook, 3), "total_s": round(healthy + hook, 3)})
        res["controller_restart"] = timings
        hooks = []
        for _ in range(3):
            t0 = time.monotonic()
            out = json.loads(sh("docker", "exec", st.cid, "/usr/local/bin/blobstore", "reset").stdout)
            took = time.monotonic() - t0
            hook = st.issue_keys()
            hooks.append({"exec_reset_s": round(took, 3), "store_ms": out["ms"], "ok": out["ok"], "hook_s": round(hook, 3),
                          "total_s": round(took + hook, 3)})
        res["reset_hook"] = hooks
    ok = (res["user"] == "65532:65532" and res["read_only_rootfs"] and res["write_root_refused"]
          and set(res["tmpfs"]) == {"/data", "/run/blob"} and all(h["ok"] for h in hooks))
    worst = max(t["total_s"] for t in timings)
    return save("PB11", {"pass": ok, "summary": f"controller accepts the service; restart+hook <= {worst} s, "
                                                f"in-place reset+hook <= {max(h['total_s'] for h in hooks)} s", **res})


def pb12():
    with Stack("PB12") as st:
        res = st.json_client("python3", "/pb/probes/PB12/pb12.py")
    ok = (res["base_objects"] == 10000 and res["clone_objects"] == 10000 and res["clone_listed"] == 10000
          and res["create_ms_max"] < 100 and res["used_bytes_before"] == res["used_bytes_after_10_clones"] and res["base_unchanged"])
    return save("PB12", {"pass": ok, "summary": f"10 clones of 10,000 objects: CreateBucket median {res['create_ms_median']} ms, "
                                                f"max {res['create_ms_max']} ms; used_bytes unchanged", **res})


def pb13():
    suite_dir = Path("/tmp/pb-botocore")
    if not (suite_dir / "tests/unit/auth/aws4_testsuite").is_dir():
        sh("rm", "-rf", suite_dir)
        sh("git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", "https://github.com/boto/botocore", suite_dir)
        sh("git", "-C", suite_dir, "sparse-checkout", "set", "tests/unit/auth/aws4_testsuite")
    commit = sh("git", "-C", suite_dir, "rev-parse", "HEAD").stdout.strip()
    vectors = json.loads(sh(sys.executable, "-I", HERE / "PB13" / "aws4_suite.py", suite_dir / "tests/unit/auth/aws4_testsuite",
                            env=dict(os.environ, BLOB_LIB=str(TEMPLATES)), check=False).stdout)
    unit = sh(sys.executable, "-m", "unittest", "-v", "test_blob_client", check=False,
              env=dict(os.environ, PYTHONPATH=str(REPO / "scripts" / "atlas")))
    with Stack("PB13") as st:
        live = st.json_client("python3", "/pb/probes/PB13/pb13.py")
    live_ok = not any(isinstance(v, str) and v.startswith("FAIL") for v in live.values()) and live["error_code"] == "NoSuchKey"
    ok = live_ok and not vectors["failed"] and unit.returncode == 0
    return save("PB13", {"pass": ok, "summary": f"{len(live)} live grader calls; aws4 suite {vectors['passed']} passed, "
                                                f"{len(vectors['skipped'])} skipped (path normalisation); S3 doc vectors "
                                                f"{'pass' if unit.returncode == 0 else 'FAIL'}",
                         "live": live, "aws4_testsuite": vectors, "botocore_commit": commit,
                         "unit_tests": (unit.stdout + unit.stderr)[-900:]})


def build():
    env = dict(os.environ)
    for tag, objects, mb in (("full", 20000, 150), ("small", 2000, 15)):
        t0 = time.monotonic()
        sh("docker", "compose", "-f", BS / "docker-compose.yaml", "-p", "pb-build", "build",
           env=dict(env, SEED_TAG=tag, SEED_OBJECTS=str(objects), SEED_MB=str(mb)))
        print(f"built odyssey-blobstore-probe:{tag} in {time.monotonic() - t0:.0f} s", flush=True)
    t0 = time.monotonic()
    sh("docker", "buildx", "build", "--platform", "linux/arm64", "--load", "-t", "odyssey-blobstore-probe:small-arm64",
       "--build-context", f"blobstore={TEMPLATES / 'odyssey-platform' / 'blobstore'}", "--build-context", f"blobclient={TEMPLATES}",
       "--build-arg", "OBJECTS=2000", "--build-arg", "TOTAL_MB=15", "--target", "blob", BS)
    print(f"built odyssey-blobstore-probe:small-arm64 in {time.monotonic() - t0:.0f} s", flush=True)
    sh("docker", "build", "-t", CLIENTS, BS / "conformance")
    print("built clients", flush=True)


PROBES = {"PB1": pb1, "PB2": pb2, "PB3": pb3, "PB4": pb4, "PB5": pb5, "PB6": pb6, "PB7": pb7, "PB8": pb8, "PB9": pb9,
          "PB10": pb10, "PB11": pb11, "PB12": pb12, "PB13": pb13, "compat": compat}


def main(argv):
    if argv == ["build"]:
        build()
        return 0
    names = list(PROBES) if argv == ["all"] else argv
    failed = []
    for name in names:
        try:
            result = PROBES[name]()
            results = result.values() if name == "compat" else [result]
            if any(not r.get("pass") for r in results):
                failed.append(name)
        except Exception as exc:  # a probe that could not run is a failure, recorded
            save(name, {"pass": False, "summary": f"probe error: {type(exc).__name__}: {exc}"[:2000]})
            failed.append(name)
    print("failed:", failed or "none")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
