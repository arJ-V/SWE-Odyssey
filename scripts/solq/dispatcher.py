#!/usr/bin/env python3
"""Run queue dispatcher: runs queued paired runs ONE AT A TIME and saves them to S3.

Runs on the small `odyssey-sol-dispatcher` instance as a systemd service (Restart=always).

  SQS FIFO queue (one message group) -> this loop -> ssh to the build box -> box_paired.sh
  -> validity scan (API / key / infra faults are quarantined and rerun) -> results to S3.

Environment: SOLQ_QUEUE_URL, SOLQ_BUCKET, SOLQ_KEY_PARAM, AWS_REGION.
Each job names a model key (box_paired.sh): gpt62sol (Codex, OpenAI key) or opus55 (Claude Code,
Anthropic key). The key is read from SSM into memory and handed to the box on ssh stdin; it is
never written to disk here or on the box. A stopped build box is started for its job and stopped
again afterwards, so the queue runs unattended. A job may carry a budget: a sequence is not
started when the spend recorded for its budget group plus the expected cost would exceed it.
"""
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

import boto3

REGION = os.environ.get("AWS_REGION", "us-east-1")
QUEUE = os.environ["SOLQ_QUEUE_URL"]
BUCKET = os.environ["SOLQ_BUCKET"]
KEY_PARAM = os.environ.get("SOLQ_KEY_PARAM", "/odyssey/openai-api-key")
ANTHROPIC_KEY_PARAM = os.environ.get("SOLQ_ANTHROPIC_KEY_PARAM", "/odyssey/anthropic-api-key")
STATE = Path(os.environ.get("SOLQ_STATE", "/var/lib/solq"))
POLL = int(os.environ.get("SOLQ_POLL", "120"))
SSH_KEY = os.environ.get("SOLQ_SSH_KEY", str(Path.home() / ".ssh" / "solq_ed25519"))
MODEL = "gpt-6.2-sol"
# model key -> harness, SSM parameter and API model id. The model key is box_paired.sh's first
# argument and the prefix of every job name run_paired.py writes.
MODELS = {
    "gpt62sol": {"harness": "codex", "param": KEY_PARAM, "provider": "openai", "model": MODEL},
    "opus55": {"harness": "claude-code", "param": ANTHROPIC_KEY_PARAM, "provider": "anthropic",
               "model": "claude-opus-5-5"},
}
DEFAULT_SEQUENCE_COST = 35.0  # USD, expected cost of one sequence before any has finished

sqs = boto3.client("sqs", region_name=REGION)
s3 = boto3.client("s3", region_name=REGION)
ssm = boto3.client("ssm", region_name=REGION)
ec2 = boto3.client("ec2", region_name=REGION)

SAFE = {
    "seq": re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$"),
    "repo": re.compile(r"^~/[A-Za-z0-9._-]{1,60}$"),
    "jobs": re.compile(r"^jobs/[A-Za-z0-9._-]{1,60}(/[A-Za-z0-9._-]{1,60}){0,3}$"),
    "instance_id": re.compile(r"^i-[0-9a-f]{8,20}$"),
    "box": re.compile(r"^odyssey-build-[0-9]{1,2}$"),
    "id": re.compile(r"^[A-Za-z0-9-]{6,64}$"),
    "group": re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$"),
}


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(*a):
    print(now(), *a, flush=True)


# ---------------------------------------------------------------- validation

def validate(job):
    """Return a cleaned job dict or raise ValueError. Never trusts the message beyond this."""
    if not isinstance(job, dict):
        raise ValueError("message is not a JSON object")
    out = {}
    for k in ("id", "seq", "box", "instance_id", "repo", "jobs"):
        v = job.get(k)
        if not isinstance(v, str) or not SAFE[k].match(v) or ".." in v:
            raise ValueError(f"bad or missing field {k!r}: {v!r}")
        out[k] = v
    out["passes"] = int(job.get("passes", 1))
    if not 1 <= out["passes"] <= 5:
        raise ValueError("passes must be 1..5")
    only = job.get("only")
    if only not in (None, "exp", "fresh"):
        raise ValueError("only must be exp, fresh or absent")
    out["only"] = only
    out["max_retries"] = max(0, min(int(job.get("max_retries", 2)), 4))
    out["model"] = job.get("model", "gpt62sol")
    if out["model"] not in MODELS:
        raise ValueError(f"model must be one of {sorted(MODELS)}")
    if job.get("budget_usd") is not None:
        out["budget_usd"] = float(job["budget_usd"])
        if not 0 < out["budget_usd"] <= 10000:
            raise ValueError("budget_usd must be in (0, 10000]")
        g = job.get("budget_group")
        if not isinstance(g, str) or not SAFE["group"].match(g):
            raise ValueError("budget_usd needs a budget_group")
        out["budget_group"] = g
    out["note"] = str(job.get("note", ""))[:300]
    out["submitted_at"] = str(job.get("submitted_at", ""))[:40]
    return out


# ---------------------------------------------------------------- S3 status

def put_json(key, obj):
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(obj, indent=2).encode(), ContentType="application/json")


def status(state, **kw):
    body = {"state": state, "heartbeat": now(), **kw}
    try:
        put_json("status.json", body)
    except Exception as e:  # status is best effort
        log("status write failed", e)


def control(name):
    try:
        s3.head_object(Bucket=BUCKET, Key=f"control/{name}")
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- key

def get_key(model="gpt62sol"):
    p = ssm.get_parameter(Name=MODELS[model]["param"], WithDecryption=True)["Parameter"]
    return p["Value"].strip(), p["Version"]


def key_ok(key, model="gpt62sol"):
    """(True|False|None, why): False is a key fault (rejected, or no credit left), None is unknown."""
    m = MODELS[model]
    if m["provider"] == "openai":
        req = urllib.request.Request(f"https://api.openai.com/v1/models/{m['model']}",
                                     headers={"Authorization": f"Bearer {key}"})
    else:
        # A one-word request: the models endpoint answers 200 even with no credit left, a message does not.
        body = json.dumps({"model": m["model"], "max_tokens": 32, "output_config": {"effort": "low"},
                           "messages": [{"role": "user", "content": "Reply with: ok"}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                     headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                              "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status == 200, str(r.status)
    except urllib.error.HTTPError as e:
        text = e.read()[:400].decode(errors="replace")
        if e.code in (401, 403) or (e.code == 400 and re.search(r"credit balance|billing|quota", text, re.I)):
            return False, f"HTTP {e.code}: {text[:160]}"
        return None, f"HTTP {e.code}: {text[:160]}"   # rate limit, overload, server error: not the key
    except Exception as e:
        return None, f"network: {e}"  # unknown, not a key fault


def wait_for_good_key(job_id=None, model="gpt62sol", on_bad=None):
    """Block until the key in SSM passes the check. Returns the key.

    A rejected key is checked again when its SSM version changes, and every 30 minutes anyway
    (credit added to an Anthropic account revives the same key). on_bad runs once when the key
    is first found bad (the caller stops the box it started)."""
    bad_version, bad_at, told = None, 0.0, False
    provider = MODELS[model]["provider"]
    while True:
        key, version = get_key(model)
        if version != bad_version or time.time() - bad_at > 1800:
            ok, why = key_ok(key, model)
            if ok:
                return key
            if ok is None:
                status("waiting", reason=f"cannot use the {provider} API ({why})", job=job_id)
                time.sleep(120)
                continue
            bad_version, bad_at = version, time.time()
            log("key check failed:", why)
            if on_bad and not told:
                told = True
                try:
                    on_bad()
                except Exception as e:
                    log("on_bad failed", e)
        status("paused", reason=f"{provider} key rejected or out of credit (version {bad_version}); update it "
                                f"with `solq.py key --provider {provider}` or add credit, and the queue resumes "
                                "by itself", job=job_id)
        time.sleep(300)


# ---------------------------------------------------------------- ssh

def box_ip(instance_id):
    r = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]
    if r["State"]["Name"] != "running":
        raise RuntimeError(f"{instance_id} is {r['State']['Name']}")
    return r["PrivateIpAddress"]


def box_state(instance_id):
    return ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]["State"]["Name"]


def ensure_box(job):
    """Start the job's build box if it is stopped (remembering that we did) and wait for ssh."""
    iid = job["instance_id"]
    st = box_state(iid)
    if st == "stopping":
        ec2.get_waiter("instance_stopped").wait(InstanceIds=[iid])
        st = "stopped"
    if st == "stopped":
        log("starting", job["box"], iid)
        status("starting box", job=job["id"], seq=job["seq"], box=job["box"])
        ec2.start_instances(InstanceIds=[iid])
        job["box_started"] = True
        save(job)
    if st != "running":
        ec2.get_waiter("instance_running").wait(InstanceIds=[iid])
    ip = box_ip(iid)
    for _ in range(40):  # sshd and docker come up a minute or two after "running"
        r = ssh(ip, "docker info >/dev/null 2>&1 && echo up", timeout=60)
        if r.stdout.strip() == "up":
            return ip
        time.sleep(15)
    raise RuntimeError(f"{job['box']} started but ssh/docker never came up")


def release_box(job):
    """Stop the box if this dispatcher started it (never a box someone else started)."""
    if job.get("box_started"):
        try:
            ec2.stop_instances(InstanceIds=[job["instance_id"]])
            log("stopped", job["box"])
        except Exception as e:
            log("stop failed", job["box"], e)
        job["box_started"] = False


def all_build_ips():
    res = ec2.describe_instances(Filters=[{"Name": "tag:Name", "Values": ["odyssey-build-*"]},
                                          {"Name": "instance-state-name", "Values": ["running"]}])
    return {i["InstanceId"]: i["PrivateIpAddress"] for r in res["Reservations"] for i in r["Instances"]}


def ssh(ip, command, stdin=None, timeout=300):
    cmd = ["ssh", "-i", SSH_KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
           "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30", f"ubuntu@{ip}", command]
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)


def paired_running(ip):
    r = ssh(ip, "ps -eo args | grep -c '[r]un_paired.py'", timeout=60)
    if r.returncode not in (0, 1):
        raise RuntimeError(f"ssh {ip}: {r.stderr.strip()[:200]}")
    return int((r.stdout.strip() or "0")) > 0


PREFLIGHT = r'''
set -u
cd {repo} || {{ echo "FAIL repo {repo} missing"; exit 0; }}
grep -q '^  {model})' scripts/atlas/box_paired.sh || {{ echo "FAIL box_paired.sh has no model key {model}"; exit 0; }}
grep -q '"{harness}": \["--ak", "reasoning_effort=high"\]' scripts/atlas/run_paired.py || {{ echo "FAIL run_paired.py does not pin {harness} to high effort"; exit 0; }}
test -f sequences/{seq}/sequence.toml || {{ echo "FAIL sequences/{seq}/sequence.toml missing"; exit 0; }}
test -x "$HOME/.local/bin/harbor" || {{ echo "FAIL harbor missing"; exit 0; }}
command -v uv >/dev/null || test -x "$HOME/.local/bin/uv" || {{ echo "FAIL uv missing"; exit 0; }}
docker info >/dev/null 2>&1 || {{ echo "FAIL docker not usable"; exit 0; }}
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9); [ "$free" -ge 30 ] || {{ echo "FAIL only ${{free}}G free"; exit 0; }}
PATH="$HOME/.local/bin:$PATH" timeout 600 uv run -q --python 3.12 python -c "
import sys, tempfile; from pathlib import Path; sys.path.insert(0, 'scripts/atlas'); import compile_atlas
a = compile_atlas.load(Path('sequences/{seq}'))
with tempfile.TemporaryDirectory() as d:
    t = compile_atlas.compile_paired(a, Path(d) / 'tasks', agent_clis=('claude-code', 'kimi-cli'))
    print('compiled', len(t), 'tasks')
" >/tmp/solq-preflight.out 2>&1 || {{ echo "FAIL sequence does not compile: $(tail -3 /tmp/solq-preflight.out | tr '\n' ' ')"; exit 0; }}
echo OK
'''


def install_launcher(job, ip):
    """Bring the box's box_paired.sh up to date (code/box_paired.sh in the bucket) if it lacks the job's model."""
    r = ssh(ip, f"grep -q '^  {job['model']})' {job['repo']}/scripts/atlas/box_paired.sh && echo has", timeout=60)
    if r.stdout.strip() == "has":
        return
    body = s3.get_object(Bucket=BUCKET, Key="code/box_paired.sh")["Body"].read().decode()
    r = ssh(ip, f"cd {job['repo']} && cp scripts/atlas/box_paired.sh scripts/atlas/box_paired.sh.pre-{job['model']} "
                f"&& cat > scripts/atlas/box_paired.sh && echo installed", stdin=body, timeout=60)
    if "installed" not in r.stdout:
        raise RuntimeError(f"installing box_paired.sh failed: {r.stderr.strip()[:200]}")
    log("installed box_paired.sh on", job["box"])


def preflight(job, ip):
    """Returns None if fine, else a reason. Raises on transient (ssh) trouble."""
    install_launcher(job, ip)
    r = ssh(ip, "bash -s", stdin=PREFLIGHT.format(repo=job["repo"], seq=job["seq"], model=job["model"],
                                                  harness=MODELS[job["model"]]["harness"]), timeout=900)
    if r.returncode != 0 and not r.stdout:
        raise RuntimeError(f"ssh preflight: {r.stderr.strip()[:300]}")
    out = r.stdout.strip().splitlines()
    last = out[-1] if out else "FAIL no output"
    return None if last == "OK" else last


# ---------------------------------------------------------------- run

LAUNCH = ("cd {repo} && mkdir -p {jobs} && IFS= read -r k; printf '%s\\n' \"$k\" | "
          "ATLAS_HARBOR_SLOTS=1 setsid nohup bash scripts/atlas/box_paired.sh {model} sequences/{seq} {jobs} "
          "--passes {passes} --fresh-parallel 1 {only} > {jobs}/solq-{id}-a{attempt}.log 2>&1 & "
          "echo $! > {jobs}/solq.pid; unset k; cat {jobs}/solq.pid")

SCAN = r'''
import glob, json, os, re, sys
jobs = os.path.expanduser(sys.argv[1]); label = sys.argv[2]; out = {}
KEY = r"401 Unauthorized|invalid_api_key|insufficient_quota|expired_secret_key|token_invalidated|invalid x-api-key|authentication_error|[Cc]redit balance is too low|billing_error"
for d in sorted(glob.glob(os.path.join(jobs, label + "-*-p*"))):
    if not os.path.isdir(d): continue
    faults = []
    for f in glob.glob(d + "/*/**/claude-code.txt", recursive=True):
        # only Claude Code's own result / error events count, never tool output inside the session
        for line in open(f, errors="ignore"):
            if '"is_error":true' not in line and '"error":' not in line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "result" and ev.get("is_error"):
                t = str(ev.get("result", ""))[:400]
            elif ev.get("type") == "assistant" and ev.get("error"):
                t = str(ev.get("error"))[:400]
            else:
                continue
            if re.search(KEY, t):
                faults.append(["key", f[len(d) + 1:]])
            elif re.search(r"API Error|overloaded|rate_limit|api_error", t):
                faults.append(["api", t[:160]])
    for f in glob.glob(d + "/*/**/codex.txt", recursive=True):
        # only Codex's own event lines count; the agent's tool output (file contents) may mention 401 etc.
        events = [l for l in open(f, errors="ignore") if l.startswith('{"type":"error"') or l.startswith('{"type":"turn.failed"')]
        t = "".join(events)
        if re.search(KEY, t):
            faults.append(["key", f[len(d) + 1:]])
        elif any(l.startswith('{"type":"turn.failed"') for l in events):
            m = re.search(r'"type":"turn.failed","error":\{"message":"([^"]{0,160})', t)
            faults.append(["api", m.group(1) if m else f[len(d) + 1:]])
    for f in glob.glob(d + "/*/result.json"):
        for et in sorted(set(re.findall(r'"exception_type":\s*"(\w+)"', open(f, errors="ignore").read()))):
            if et != "AgentTimeoutError":
                faults.append(["infra", et])
    out[os.path.basename(d)] = {"done": os.path.exists(d + "/result.json"), "faults": faults[:6]}
print(json.dumps(out))
'''


def save(job):
    """The current job lives in S3 so a restarted dispatcher (new Fargate task) picks it up."""
    put_json("state/current.json", job)


def load_current():
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key="state/current.json")["Body"].read())
    except s3.exceptions.NoSuchKey:
        return None


def clear_current():
    s3.delete_object(Bucket=BUCKET, Key="state/current.json")


def install_ssh_key():
    """Fetch the dispatcher's SSH key for the build boxes from SSM into the container's ~/.ssh."""
    path = Path(SSH_KEY)
    if path.exists():
        return
    name = os.environ.get("SOLQ_SSH_PARAM", "/odyssey/solq-ssh-key")
    value = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value.strip() + "\n")


def remote_alive(ip, pid):
    r = ssh(ip, f"kill -0 {int(pid)} 2>/dev/null && echo alive || echo gone", timeout=60)
    if r.returncode != 0 and not r.stdout:
        raise RuntimeError(f"ssh: {r.stderr.strip()[:200]}")
    return r.stdout.strip() == "alive"


def kill_run(job, ip):
    pid = int(job["pid"])
    seq = job["seq"]
    ssh(ip, f"kill -TERM -- -{pid} 2>/dev/null; sleep 20; kill -KILL -- -{pid} 2>/dev/null; "
            f"docker ps --format '{{{{.Names}}}}' | grep -i '^{seq}__paired' | xargs -r docker rm -f >/dev/null 2>&1; true",
        timeout=180)


def scan(job, ip):
    r = ssh(ip, f"python3 - {job['repo']}/{job['jobs']} {job['model']}", stdin=SCAN, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"scan: {r.stderr.strip()[:300]}")
    return json.loads(r.stdout)


def quarantine(job, ip, names, why):
    q = f"jobs/solq-quarantine/{job['seq']}/{job['id']}-a{job['attempt']}"
    mv = " ".join(shlex.quote(n) for n in names)
    r = ssh(ip, f"cd {job['repo']} && Q=$PWD/{q} && mkdir -p $Q && cd {job['jobs']} && mv {mv} $Q/ && "
                f"rm -f segments.csv {job['model']}.speedup.json {job['model']}.gain.json && echo moved", timeout=120)
    if "moved" not in r.stdout:
        raise RuntimeError(f"quarantine failed: {r.stderr.strip()[:300]}")
    job.setdefault("quarantined", []).append({"attempt": job["attempt"], "jobs": names, "why": why})


def summary_line(job, ip):
    r = ssh(ip, f"cd {job['repo']}/{job['jobs']} && grep -h -E 'experience (speedup|gain)' solq-{job['id']}-a*.log | tail -1", timeout=60)
    return r.stdout.strip()


def upload(job, ip):
    """Mirror the run's jobs dir (minus compiled tasks) and its quarantine to S3."""
    local = STATE / "runs" / job["id"]
    local.mkdir(parents=True, exist_ok=True)
    e = f"ssh -i {SSH_KEY} -o BatchMode=yes -o StrictHostKeyChecking=accept-new"
    for src, dst in ((f"{job['repo']}/{job['jobs']}/", local / "jobs"),
                     (f"{job['repo']}/jobs/solq-quarantine/{job['seq']}/", local / "quarantine")):
        dst.mkdir(parents=True, exist_ok=True)
        subprocess.run(["rsync", "-a", "--exclude", "tasks/", "-e", e, f"ubuntu@{ip}:{src}", str(dst) + "/"],
                       capture_output=True, timeout=1800)
    prefix = f"runs/{job['seq']}/{job['id']}/"
    for path in local.rglob("*"):
        if path.is_file():
            key = prefix + str(path.relative_to(local))
            try:
                head = s3.head_object(Bucket=BUCKET, Key=key)
                if head["ContentLength"] == path.stat().st_size and path.suffix not in (".log", ".json", ".csv", ".txt"):
                    continue
            except Exception:
                pass
            s3.upload_file(str(path), BUCKET, key)
    put_json(prefix + "job.json", job)


# ---------------------------------------------------------------- one job

INDEX_KEYS = ("id", "seq", "box", "repo", "jobs", "model", "only", "passes", "attempt", "outcome", "detail",
              "submitted_at", "started_at", "finished_at", "note", "quarantined", "cost_usd", "budget_group")

COST = r'''
import csv, glob, json, os, sys
jobs = os.path.expanduser(sys.argv[1]); quar = os.path.expanduser(sys.argv[2]); total = 0.0
f = os.path.join(jobs, "segments.csv")
if os.path.exists(f):
    for r in csv.DictReader(open(f)):
        try: total += float(r.get("reported_cost_usd") or r.get("sdc_usd") or 0)
        except ValueError: pass
# quarantined trials have no segment rows: add what Claude Code reported for them
for f in glob.glob(quar + "*/**/claude-code.txt", recursive=True):  # quar is the <id>-a prefix
    for line in open(f, errors="ignore"):
        if '"type":"result"' in line:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            for u in (ev.get("model_usage_since_last_result") or {}).values():
                total += float(u.get("costUSD") or 0)
print(round(total, 2))
'''


def run_cost(job, ip):
    try:
        r = ssh(ip, f"python3 - {job['repo']}/{job['jobs']} {job['repo']}/jobs/solq-quarantine/{job['seq']}/{job['id']}-a",
                stdin=COST, timeout=300)
        return float(r.stdout.strip())
    except Exception as e:
        log("cost unknown", e)
        return None


def budget_check(job):
    """None if the job may start, else why not. Spend = cost_usd of finished jobs in the same group."""
    if not job.get("budget_usd"):
        return None
    spent, costs = 0.0, []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="index/"):
        for o in page.get("Contents", []):
            j = json.loads(s3.get_object(Bucket=BUCKET, Key=o["Key"])["Body"].read())
            if j.get("budget_group") == job["budget_group"] and j.get("cost_usd") is not None:
                spent += j["cost_usd"]
                if j.get("outcome") == "done":
                    costs.append(j["cost_usd"])
    expected = max(costs) if costs else DEFAULT_SEQUENCE_COST
    left = job["budget_usd"] - spent
    if expected > left:
        return f"budget: ${spent:.2f} of ${job['budget_usd']:.0f} spent in {job['budget_group']}; " \
               f"${left:.2f} left < ${expected:.2f} expected for a sequence"
    return None


def finish(job, outcome, detail, ip=None):
    job.update(outcome=outcome, detail=detail, finished_at=now())
    if ip and job.get("started_at"):
        job["cost_usd"] = run_cost(job, ip)
    if ip:
        try:
            if not job.get("tail"):
                r = ssh(ip, f"cd {job['repo']}/{job['jobs']} 2>/dev/null && tail -5 solq-{job['id']}-a*.log 2>/dev/null | tail -5", timeout=60)
                job["tail"] = r.stdout[-1500:]
            upload(job, ip)
        except Exception as e:
            job["upload_error"] = str(e)[:300]
    put_json(f"runs/{job['seq']}/{job['id']}/job.json", job)
    put_json(f"index/{job['finished_at']}-{job['seq']}-{job['id']}.json", {k: job.get(k) for k in INDEX_KEYS})
    log("finished", job["seq"], job["id"], outcome, detail[:200])
    release_box(job)


def wait_for_single_agent(job):
    """One Sol agent at a time across every build box: wait while any run_paired is alive."""
    while True:
        busy = []
        for iid, bip in all_build_ips().items():
            try:
                if paired_running(bip):
                    busy.append(iid)
            except Exception as e:
                log("cannot check", iid, e)
        if not busy:
            return True
        status("waiting", reason=f"run_paired already running on {busy}", job=job["id"], seq=job["seq"])
        if control(f"cancel-{job['id']}"):
            finish(job, "cancelled", "cancelled while waiting")
            return False
        time.sleep(POLL)


def run_job(job):
    job.setdefault("model", "gpt62sol")
    if not job.get("pid"):
        if not wait_for_single_agent(job):
            return
        if not job.get("started_at"):
            why = budget_check(job)
            if why:
                finish(job, "skipped", why)
                return
    ip = ensure_box(job)
    if not job.get("pid"):
        if not job.get("preflight_ok"):
            why = preflight(job, ip)
            if why:
                finish(job, "rejected", why)
                return
            job["preflight_ok"] = True
            save(job)
    while True:
        if not job.get("pid"):
            stopped = []

            def stop_while_waiting():
                if job.get("box_started"):
                    release_box(job)
                    stopped.append(True)
                    save(job)
            key = wait_for_good_key(job["id"], job["model"], on_bad=stop_while_waiting)
            if stopped:
                key = None
                ip = ensure_box(job)
                key = wait_for_good_key(job["id"], job["model"])
            job["attempt"] = job.get("attempt", 0) + 1
            only = f"--only {job['only']}" if job["only"] else ""
            cmd = LAUNCH.format(repo=job["repo"], jobs=job["jobs"], seq=job["seq"], passes=job["passes"], model=job["model"],
                                only=only, id=job["id"], attempt=job["attempt"])
            r = ssh(ip, cmd, stdin=key + "\n", timeout=120)
            key = None
            pid = (r.stdout.strip().splitlines() or [""])[-1]
            if not pid.isdigit():
                raise RuntimeError(f"launch failed: {r.stderr.strip()[:300]}")
            job["pid"] = int(pid)
            job.setdefault("started_at", now())
            save(job)
            log("launched", job["seq"], job["id"], "attempt", job["attempt"], "pid", pid)
        last_upload = time.time()
        stopped_for_key = False
        while remote_alive(ip, job["pid"]):
            status("running", job=job["id"], seq=job["seq"], box=job["box"], attempt=job["attempt"],
                   started=job.get("started_at"))
            if control(f"cancel-{job['id']}"):
                kill_run(job, ip)
                finish(job, "cancelled", "cancelled by control file", ip)
                return
            res = scan(job, ip)
            if any(f[0] == "key" for v in res.values() for f in v["faults"]):
                log("key fault mid-run; stopping run")
                kill_run(job, ip)
                stopped_for_key = True
                break
            if time.time() - last_upload > 1800:
                try:
                    upload(job, ip)
                except Exception as e:
                    log("periodic upload failed", e)
                last_upload = time.time()
            time.sleep(POLL)
        # the run has exited (or was stopped): judge every job it produced
        res = scan(job, ip)
        bad = {n: v for n, v in res.items() if v["faults"] or not v["done"]}
        key_fault = stopped_for_key or any(f[0] == "key" for v in bad.values() for f in v["faults"])
        if bad:
            quarantine(job, ip, sorted(bad), json.dumps({n: v["faults"][:2] for n, v in bad.items()})[:800])
            job.pop("pid", None)
            if key_fault:
                job["attempt"] -= 1          # a dead key does not use up a retry
                save(job)
                continue
            if job["attempt"] <= job["max_retries"]:
                save(job)
                continue
            finish(job, "incomplete", f"{len(bad)} job(s) still invalid after {job['attempt']} attempts", ip)
            return
        line = summary_line(job, ip)
        if not res or not line:
            finish(job, "failed", "no experience-gain line; see tail", ip)
        else:
            finish(job, "done", line, ip)
        return


# ---------------------------------------------------------------- loop

def main():
    STATE.mkdir(parents=True, exist_ok=True)
    install_ssh_key()
    log("dispatcher up", QUEUE, BUCKET)
    while True:
        try:
            if control("pause"):
                status("paused", reason="control/pause is set (solq.py resume clears it)")
                time.sleep(60)
                continue
            job = load_current()
            if job:
                run_job(job)
                clear_current()
                continue
            got = sqs.receive_message(QueueUrl=QUEUE, MaxNumberOfMessages=1, WaitTimeSeconds=20,
                                      VisibilityTimeout=600).get("Messages", [])
            if not got:
                status("idle")
                continue
            msg = got[0]
            try:
                job = validate(json.loads(msg["Body"]))
            except Exception as e:
                put_json(f"rejected/{now()}.json", {"error": str(e), "body": msg["Body"][:2000]})
                log("rejected message:", e)
            else:
                job["received_at"] = now()
                save(job)
            sqs.delete_message(QueueUrl=QUEUE, ReceiptHandle=msg["ReceiptHandle"])
        except Exception as e:
            log("error:", e)
            traceback.print_exc()
            status("error", reason=str(e)[:500], retry_in_s=120)
            try:  # a job that keeps erroring (box gone, repo broken) is failed after ~30 min, not retried forever
                job = load_current()
                if job:
                    job["errors"] = job.get("errors", 0) + 1
                    if job["errors"] >= 15 and not job.get("pid"):
                        finish(job, "failed", f"dispatcher error x15: {e}"[:500])
                        clear_current()
                    else:
                        save(job)
            except Exception as e2:
                log("error bookkeeping failed:", e2)
            time.sleep(120)


if __name__ == "__main__":
    sys.exit(main())
