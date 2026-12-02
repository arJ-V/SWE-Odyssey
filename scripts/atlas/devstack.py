#!/usr/bin/env python3
"""A local stack for authoring a sequence: the platform of one trial, kept up, without Harbor.

    devstack.py up     <sequence>                       build the agent image, start the platform
    devstack.py state  <sequence> <ticket> [--gold]     reset; /app = the ticket's start state (base +
                                                        gold of the tickets before it), deployed.
                                                        --gold: also apply and deploy its reference
    devstack.py sh     <sequence> -- <command...>       run a command in the workstation, in /app, as the
                                                        builder (--verifier: with a grader-only key instead)
    devstack.py grade  <sequence> <ticket>              grade the current tree and platform as test.sh would
    devstack.py diff   <sequence>                       the working tree's change since `state` (a gold.patch)
    devstack.py check  <sequence> <ticket> [--action A] reset, start state, apply A and deploy, grade.
                                                        A = reference (default) | nop | known-bad:<name> | patch:<file>
    devstack.py chain  <sequence> [--action A] [--from ID] [--upto ID]
                                                        `check` for every ticket in order; one line each
    devstack.py down   <sequence>                       remove everything

It runs the same pieces as a trial (docker-compose.yaml of the sequence): LocalStack at the pinned
digest with the sequence's SERVICES, the credential proxy and deny-guard with the sequence's
builder policy, and a workstation built from the Dockerfile's `agent` target. `state` and `check`
do what the controller and setup.sh do at the start of a step (restart LocalStack, remove Lambda
containers, new ProvisioningOperator key, rebuild /app, `deploy/deploy.py --all` as the builder);
`grade` does what test.sh does (a grading copy of /app, a grader-only key, the ticket's run.sh, the
regression checks, verdict.py). What it leaves out is what only matters with an untrusted agent:
the PID-1 guard, the reset controller's tokens and the tamper checks. It is for building and
debugging tickets; a ticket is validated with validate_ticket.py and validate_chain.py.

The working tree is a host directory, <work>/<name>/app (default work dir: build/devstack),
mounted at /app: edit it on the host, deploy with `sh`, save the change with `diff`. `state` and
`check` replace it; they refuse when it has unsaved changes unless --discard is given.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import compile_atlas  # noqa: E402

BUILDER_USER, VERIFIER_USER = "ProvisioningOperator", "VerifierOperator"
ALLOW_ALL = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]}
PROTECTED_NAMES = ("conftest.py", "pytest.py", "_pytest", "sitecustomize.py", "usercustomize.py", "*.pth")
LS_PYTHON = "/opt/code/localstack/.venv/bin/python"

# The controller's bootstrap script: runs inside the LocalStack container with the root key.
IAM_SCRIPT = r'''
import json, sys, boto3
args = json.loads(sys.argv[1])
iam = boto3.client("iam", endpoint_url="http://localhost:4566", region_name="us-east-1",
                   aws_access_key_id="test", aws_secret_access_key="test")
user = args["user"]
try:
    iam.get_user(UserName=user)
except iam.exceptions.NoSuchEntityException:
    iam.create_user(UserName=user)
for key in iam.list_access_keys(UserName=user).get("AccessKeyMetadata", []):
    iam.delete_access_key(UserName=user, AccessKeyId=key["AccessKeyId"])
iam.put_user_policy(UserName=user, PolicyName=args["policy_name"], PolicyDocument=args["policy"])
key = iam.create_access_key(UserName=user)["AccessKey"]
print(json.dumps({"access_key": key["AccessKeyId"], "secret_key": key["SecretAccessKey"]}))
'''


def run(cmd: list[str], *, check: bool = True, capture: bool = True, input_text: str | None = None,
        timeout: float | None = None) -> subprocess.CompletedProcess:
    done = subprocess.run(cmd, capture_output=capture, text=True, input=input_text, timeout=timeout)
    if check and done.returncode != 0:
        raise SystemExit(f"command failed ({done.returncode}): {' '.join(cmd[:8])} ...\n"
                         f"{(done.stdout or '')[-2000:]}{(done.stderr or '')[-2000:]}")
    return done


class Stack:
    def __init__(self, sequence: Path, work: Path, name: str | None):
        self.atlas = compile_atlas.load(sequence)
        self.seq_dir = Path(sequence).resolve()
        self.env_dir = self.atlas.seq.environment.context
        self.base = self.atlas.seq.environment.base_tree
        self.name = name or f"atlasdev-{self.atlas.seq.id}"
        self.work = (work / self.name).resolve()
        self.app = self.work / "app"
        compose = (self.env_dir / "docker-compose.yaml").read_text()
        self.ls_image = re.search(r"image:\s*(localstack/localstack\S+)", compose).group(1)
        self.py_image = re.search(r"image:\s*(python:\S+)", compose).group(1)
        self.services = re.search(r"- SERVICES=(\S+)", compose).group(1)
        # extra_hosts entries of the compose file (only localstack-backend has any)
        self.extra_hosts = re.findall(r'^\s+- "([\w.-]+:[\d.]+)"\s*$', compose, re.M)
        self.net, self.shared = f"{self.name}-net", f"{self.name}-shared"
        self.ls, self.proxy, self.guard, self.ws = (f"{self.name}-{s}" for s in ("ls", "proxy", "guard", "ws"))
        self.image = f"{self.name}-agent"

    # --- lifecycle ---------------------------------------------------------------------------

    def exists(self, container: str) -> bool:
        return run(["docker", "inspect", "-f", "{{.State.Running}}", container], check=False).stdout.strip() == "true"

    def up(self) -> None:
        print(f"[devstack] building {self.image} from {self.env_dir}", flush=True)
        run(["docker", "build", "-q", "--target", "agent", "-t", self.image, str(self.env_dir)], timeout=1800)
        self.down(quiet=True)
        self.app.mkdir(parents=True, exist_ok=True)
        run(["docker", "network", "create", self.net])
        run(["docker", "volume", "create", self.shared])
        platform = self.env_dir / "platform"
        run(["docker", "run", "-d", "--name", self.ls, "--network", self.net, "--network-alias", "localstack-backend",
             "-e", f"SERVICES={self.services}", "-e", "LOCALSTACK_HOST=localstack-backend:4566",
             "-e", f"LAMBDA_DOCKER_NETWORK={self.net}", "-e", "LAMBDA_RUNTIME_EXECUTOR=docker", "-e", "DISABLE_EVENTS=0",
             "-e", "PERSISTENCE=0", "-e", "DEBUG=0", "-e", "DYNAMODB_HEAP_SIZE=512M", "-e", "AWS_DEFAULT_REGION=us-east-1",
             *[x for host in self.extra_hosts for x in ("--add-host", host)],
             "-v", "/var/run/docker.sock:/var/run/docker.sock", self.ls_image])
        run(["docker", "run", "-d", "--name", self.guard, "--network", self.net, "--network-alias", "deny-guard",
             "-e", "GUARD_UPSTREAM=http://localstack-backend:4566", "-e", "PROXY_ALLOWLIST=/shared/proxy/builder-keys",
             "-e", "BUILDER_DENY_POLICY=/guard/builder-policy.json", "-e", "PYTHONUNBUFFERED=1",
             "-v", f"{platform / 'deny_guard.py'}:/guard/deny_guard.py:ro",
             "-v", f"{platform / 'deny_guard_proxy.py'}:/guard/deny_guard_proxy.py:ro",
             "-v", f"{platform / 'builder-policy.json'}:/guard/builder-policy.json:ro",
             "-v", f"{self.shared}:/shared:ro", self.py_image, "python", "/guard/deny_guard_proxy.py"])
        run(["docker", "run", "-d", "--name", self.proxy, "--network", self.net, "--network-alias", "localstack",
             "-e", "LOCALSTACK_UPSTREAM=http://deny-guard:4566", "-e", "PROXY_ALLOWLIST=/shared/proxy/allowlist",
             "-v", f"{platform / 'localstack_proxy.py'}:/proxy/localstack_proxy.py:ro",
             "-v", f"{self.shared}:/shared:ro", self.py_image, "python", "/proxy/localstack_proxy.py"])
        run(["docker", "run", "-d", "--name", self.ws, "--network", self.net, "--init",
             "-v", f"{self.app}:/app", "-v", f"{self.shared}:/shared", "-v", f"{self.seq_dir}:/seq:ro",
             "-v", f"{HERE / 'grader_lib'}:/tests/atlas:ro", "-e", "PYTHONDONTWRITEBYTECODE=1",
             self.image, "sleep", "infinity"])
        self.wait_localstack()
        print(f"[devstack] {self.name} is up (services: {self.services}); working tree {self.app}", flush=True)

    def down(self, quiet: bool = False) -> None:
        self.remove_lambdas()
        run(["docker", "rm", "-f", "-v", self.ws, self.proxy, self.guard, self.ls], check=False)
        run(["docker", "volume", "rm", "-f", self.shared], check=False)
        run(["docker", "network", "rm", self.net], check=False)
        if not quiet:
            print(f"[devstack] {self.name} removed")

    def require_up(self) -> None:
        if not all(self.exists(c) for c in (self.ls, self.proxy, self.guard, self.ws)):
            raise SystemExit(f"{self.name} is not up; run: devstack.py up {self.seq_dir}")

    def remove_lambdas(self) -> int:
        names = run(["docker", "ps", "-a", "--format", "{{.Names}}"], check=False).stdout.split()
        victims = [n for n in names if n.startswith(f"{self.ls}-lambda-")]
        if victims:
            run(["docker", "rm", "-f", "-v", *victims], check=False)
        return len(victims)

    def wait_localstack(self, timeout: float = 240) -> None:
        wanted = [s for s in self.services.split(",") if s]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            done = run(["docker", "exec", self.ls, "curl", "-sf", "--max-time", "5",
                        "http://localhost:4566/_localstack/health"], check=False)
            try:
                health = json.loads(done.stdout).get("services", {}) if done.returncode == 0 else {}
            except ValueError:
                health = {}
            if health and all(health.get(s) in ("available", "running") for s in wanted):
                return
            time.sleep(1)
        raise SystemExit("LocalStack did not become healthy")

    # --- the controller's reset, and credentials -------------------------------------------------

    def iam_user(self, user: str, policy: str) -> dict:
        done = run(["docker", "exec", self.ls, LS_PYTHON, "-c", IAM_SCRIPT,
                    json.dumps({"user": user, "policy_name": f"{user}-policy", "policy": policy})])
        return json.loads(done.stdout.strip().splitlines()[-1])

    def ws_exec(self, script: str, *, check: bool = True, capture: bool = True, env: dict | None = None,
                input_text: str | None = None, workdir: str = "/app", timeout: float | None = None) -> subprocess.CompletedProcess:
        cmd = ["docker", "exec", "-w", workdir]
        if input_text is not None:
            cmd.append("-i")
        for key, value in (env or {}).items():
            cmd += ["-e", f"{key}={value}"]
        return run(cmd + [self.ws, "bash", "-c", script], check=check, capture=capture, input_text=input_text,
                   timeout=timeout)

    def write_shared(self, path: str, text: str) -> None:
        # The content travels as an argument, not on stdin: `docker exec -i` was seen to never pass
        # on the end of input, leaving `cat` waiting for good.
        script = (f"mkdir -p $(dirname {shlex.quote(path)}) && printf %s {shlex.quote(text)} > {shlex.quote(path)}.tmp && "
                  f"mv -f {shlex.quote(path)}.tmp {shlex.quote(path)}")
        for attempt in range(3):
            try:
                self.ws_exec(script, workdir="/", timeout=60)
                return
            except subprocess.TimeoutExpired:
                if attempt == 2:
                    raise

    def reset(self) -> float:
        start = time.monotonic()
        self.write_shared("/shared/proxy/allowlist", "")
        self.write_shared("/shared/proxy/builder-keys", "")
        self.remove_lambdas()
        run(["docker", "restart", "-t", "3", self.ls], timeout=180)
        self.wait_localstack()
        self.remove_lambdas()
        run(["docker", "restart", "-t", "1", self.proxy, self.guard], timeout=120)
        builder = self.iam_user(BUILDER_USER, (self.env_dir / "platform" / "builder-policy.json").read_text())
        self.write_shared("/shared/agent/credentials",
                          f"[default]\naws_access_key_id = {builder['access_key']}\n"
                          f"aws_secret_access_key = {builder['secret_key']}\nregion = us-east-1\n")
        self.write_shared("/shared/proxy/builder-keys", builder["access_key"] + "\n")
        self.write_shared("/shared/proxy/allowlist", builder["access_key"] + "\n")
        self.ws_exec("rm -rf /root/.aws/cli/cache /root/.aws/boto/cache /var/lib/atlas-grader; for i in $(seq 1 60); do "
                     "python3 -I -B -c 'import boto3; boto3.client(\"sts\").get_caller_identity()' >/dev/null 2>&1 "
                     "&& exit 0; sleep 1; done; echo 'builder key does not work through the proxy' >&2; exit 1",
                     workdir="/")
        return time.monotonic() - start

    # --- the working tree (setup.sh) -----------------------------------------------------------

    def git(self, *args: str, check: bool = True, input_text: str | None = None) -> subprocess.CompletedProcess:
        done = compile_atlas._git(self.app, *args, stdin=input_text)
        if check and done.returncode != 0:
            raise SystemExit(f"git {' '.join(args[:3])} failed in {self.app}:\n{done.stderr[-2000:]}")
        return done

    def dirty(self) -> bool:
        if not (self.app / ".git").is_dir():
            return False
        return bool(self.git("status", "--porcelain", check=False).stdout.strip())

    def build_tree(self, state_tickets: list[str]) -> None:
        for child in self.app.iterdir() if self.app.is_dir() else []:
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        shutil.copytree(self.base, self.app, symlinks=True, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache", ".DS_Store"))
        self.git("init", "-q")
        patch = compile_atlas.state_patch(self.atlas, state_tickets)
        if patch:
            self.git("apply", "--whitespace=nowarn", "-", input_text=patch)
        self.git("add", "-A", "-f")
        self.git("commit", "-q", "--allow-empty", "-m", "Initial commit")

    def deploy(self, components: list[str] | None) -> tuple[bool, float, str]:
        args = "--all" if components is None else " ".join(f"--component {shlex.quote(c)}" for c in components)
        start = time.monotonic()
        done = self.ws_exec(f"timeout 900 python3 -I -B deploy/deploy.py {args} 2>&1", check=False)
        self.keep_log("last-deploy" if components is None else "last-change-deploy", done.stdout)
        return done.returncode == 0, time.monotonic() - start, done.stdout

    def keep_log(self, name: str, text: str) -> Path:
        path = self.work / "logs" / f"{re.sub(r'[^A-Za-z0-9._-]', '_', name)}.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def start_state(self, ticket: str, *, discard: bool) -> dict:
        if self.dirty() and not discard:
            raise SystemExit(f"{self.app} has unsaved changes (devstack.py diff shows them); pass --discard to drop them")
        order = self.atlas.order
        state = order[:order.index(ticket)] if self.atlas.chain else []
        timings = {"reset": round(self.reset(), 1)}
        self.build_tree(state)
        ok, seconds, output = self.deploy(None)
        timings["deploy"] = round(seconds, 1)
        if not ok:
            print(output[-6000:])
            raise SystemExit(f"deploy.py --all failed from the start state of {ticket}")
        return timings

    def apply_action(self, ticket: str, action: str) -> str | None:
        """Apply and deploy the action. Returns a note when a known-bad's own deploy failed: as in a
        trial, that condition is still graded."""
        at = self.atlas.tickets[ticket]
        if action == "nop":
            return None
        if action == "reference":
            patch, components = at.ticket.gold_patch.read_text(), at.deploy
        elif action.startswith("known-bad:"):
            bad = next((b for b in at.known_bad if b["name"] == action.split(":", 1)[1]), None)
            if bad is None:
                raise SystemExit(f"{ticket} has no known-bad {action.split(':', 1)[1]}")
            patch, components = (at.directory / bad["patch"]).read_text(), list(bad.get("deploy", at.deploy))
        elif action.startswith("patch:"):
            patch, components = Path(action.split(":", 1)[1]).read_text(), at.deploy
        else:
            raise SystemExit(f"unknown action {action}")
        self.git("apply", "--whitespace=nowarn", "-", input_text=patch)
        if components:
            ok, _, output = self.deploy(components)
            if not ok and action.startswith("known-bad:"):
                return "its deploy failed: " + (output.strip().splitlines() or ["no output"])[-1][:200]
            if not ok:
                print(output[-6000:])
                raise SystemExit(f"deploying {components} after {action} failed")
        return None

    # --- grading (test.sh) -----------------------------------------------------------------------

    def grade(self, ticket: str, *, verbose: bool = False) -> dict:
        at = self.atlas.tickets[ticket]
        verifier = self.iam_user(VERIFIER_USER, json.dumps(ALLOW_ALL))
        allow = self.ws_exec("cat /shared/proxy/builder-keys", workdir="/").stdout.split()
        self.write_shared("/shared/proxy/allowlist", "\n".join(allow + [verifier["access_key"]]) + "\n")
        grading = at.full_grading
        plan: dict[str, list[str]] = {}
        for other, test in at.regression:
            plan.setdefault(other, []).append(test)
        limit = max(1, int(at.verifier_timeout * compile_atlas.RUN_TIMEOUT_SHARE))
        names = " -o ".join(f"-name {shlex.quote(n)}" for n in PROTECTED_NAMES)
        script = f"""
set -u
W=/var/lib/atlas-grader/dev; rm -rf $W; mkdir -p -m 700 /var/lib/atlas-grader $W/tree $W/results $W/tests $W/trusted
# the trusted start tree = the first commit of /app (what `state` or `check` built)
(cd /app && git -c safe.directory='*' archive "$(git -c safe.directory='*' rev-list --max-parents=0 HEAD)") | tar -xf - -C $W/trusted
(cd /app && tar --exclude=./.git --exclude=.git -cf - .) | (cd $W/tree && tar -xf -)
find $W/tree -mindepth 1 \\( {names} \\) -prune -exec rm -rf {{}} +
chmod -R a+rX $W/tree
cp -R /seq/tickets/{ticket}/tests $W/tests/ticket
printf '%s' {shlex.quote(json.dumps(grading))} > $W/tests/grading.json
printf '%s' {shlex.quote(json.dumps(plan))} > $W/tests/regression.json
for other in {' '.join(shlex.quote(o) for o in plan)}; do mkdir -p $W/tests/regression; cp -R /seq/tickets/$other/tests $W/tests/regression/$other; done
{{ cat /shared/agent/credentials; printf '\\n[verifier]\\naws_access_key_id = %s\\naws_secret_access_key = %s\\nregion = us-east-1\\n' {verifier['access_key']} {verifier['secret_key']}; }} > $W/credentials
chmod 600 $W/credentials
genv() {{ env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN -u PYTHONPATH \\
    AWS_SHARED_CREDENTIALS_FILE=$W/credentials AWS_CONFIG_FILE=/dev/null ATLAS_VERIFIER_PROFILE=verifier \\
    ATLAS_OUT=$W/results ATLAS_LIB=/tests/atlas ATLAS_TICKET_DIR=$W/tests/ticket ATLAS_REPO=$W/tree ATLAS_START_REPO=$W/trusted \\
    ATLAS_PYTHON=/opt/atlas-grader/bin/python ATLAS_GRADING=$W/tests/grading.json PYTHONDONTWRITEBYTECODE=1 "$@"; }}
cd $W/tree
started=$SECONDS
genv timeout -k 10 {limit} bash $W/tests/ticket/run.sh > $W/run.log 2>&1
code=$?
left=$(( {limit} - (SECONDS - started) )); [ $left -ge 30 ] || left=30   # one limit for both, as in test.sh
if [ {1 if plan else 0} = 1 ] && [ $code -ne 124 ] && [ $code -ne 137 ]; then
    genv timeout -k 10 $left /opt/atlas-grader/bin/python -I -B /tests/atlas/atlas_run.py regression \\
        --plan $W/tests/regression.json --root $W/tests/regression >> $W/run.log 2>&1
    rcode=$?
    if [ $code -eq 0 ] && [ $rcode -ne 0 ]; then code=$rcode; fi
fi
/opt/atlas-grader/bin/python -I -B /tests/atlas/verdict.py --results $W/results --exit $code > $W/verdict.json
echo "@@EXIT@@ $code"
echo "@@VERDICT@@ $(cat $W/verdict.json)"
echo "@@DETAILS@@ $(cat $W/results/details.json 2>/dev/null | tr -d '\\n')"
grep -ho '<testcase [^>]*' $W/results/junit-*.xml 2>/dev/null | sed -n 's/.* name="\\([^"]*\\)" .*time="\\([0-9.]*\\)".*/@@TIME@@ \\2 \\1/p'
echo "@@LOG@@"
cat $W/run.log
"""
        start = time.monotonic()
        done = self.ws_exec(script, check=False, workdir="/")
        out = done.stdout
        result = {"ticket": ticket, "seconds": round(time.monotonic() - start, 1), "exit": None, "reward": 0,
                  "outcomes": {}, "times": [], "log": out.split("@@LOG@@\n", 1)[-1] if "@@LOG@@" in out else out + done.stderr}
        for line in out.split("@@LOG@@\n", 1)[0].splitlines():
            if line.startswith("@@TIME@@"):
                _, secs, name = line.split(" ", 2)
                result["times"].append((float(secs), name))
            elif line.startswith("@@EXIT@@"):
                result["exit"] = int(line.split()[1])
            elif line.startswith("@@VERDICT@@"):
                verdict = json.loads(line.split(" ", 1)[1])
                result["reward"], result["tampered"], result["reason"] = verdict["reward"], verdict["tampered"], verdict["reason"]
            elif line.startswith("@@DETAILS@@") and line.split(" ", 1)[1:]:
                try:
                    details = json.loads(line.split(" ", 1)[1])
                except ValueError:
                    details = {}
                for group in ("fail_to_pass", "pass_to_pass", "other"):
                    for test, outcome in ((details.get(group) or {}).get("outcomes") or {}).items():
                        result["outcomes"][test] = (group, outcome)
        if result["exit"] in (124, 137):
            result["reason"] = f"run.sh timed out after {limit}s"
        return result


def expectation(stack: Stack, ticket: str, action: str, result: dict) -> list[str]:
    """What validate_ticket.py would complain about for this condition."""
    at = stack.atlas.tickets[ticket]
    grading, outcomes = at.full_grading, {t: o for t, (_, o) in result["outcomes"].items()}
    problems = []
    if result.get("tampered"):
        problems.append(f"run.sh's exit code and its reports disagree: {result.get('reason')}")
    errors = sorted(t for t, o in outcomes.items() if o not in ("passed", "failed"))
    if action.startswith("known-bad:") and result["exit"] not in (0, None):
        # A known-bad that is already failing may run the regression checks out of time; their results
        # are then missing, which is not a grader error (test.sh scores the step 0 without one).
        errors = [t for t in errors if not (":" in t and outcomes[t] == "missing")]
    if errors:
        problems.append("grader errors (not clean failures): " + ", ".join(f"{t}={outcomes[t]}" for t in errors))
    if action == "reference":
        if result["reward"] != 1:
            problems.append(f"reward {result['reward']} != 1 ({result.get('reason')})")
        missing = [t for t in grading["fail_to_pass"] + grading["pass_to_pass"] if t not in outcomes]
        if missing:
            problems.append("listed in [grading] but not reported: " + ", ".join(missing))
    else:
        if result["reward"] != 0:
            problems.append("reward 1, expected 0")
    if action == "nop":
        bad = [f"{t}={outcomes.get(t)}" for t in grading["fail_to_pass"] if outcomes.get(t) != "failed"]
        if bad:
            problems.append("F2P not cleanly failed: " + ", ".join(bad))
        bad = [f"{t}={outcomes.get(t)}" for t in grading["pass_to_pass"] if outcomes.get(t) != "passed"]
        if bad:
            problems.append("P2P not passing: " + ", ".join(bad))
    if action.startswith("known-bad:"):
        entry = next(b for b in at.known_bad if b["name"] == action.split(":", 1)[1])
        bad = [f"{t}={outcomes.get(t)}" for t in entry.get("must_fail", []) if outcomes.get(t) != "failed"]
        if bad:
            problems.append("must_fail not failed: " + ", ".join(bad))
    return problems


def report(stack: Stack, ticket: str, action: str, result: dict, timings: dict, verbose: bool,
           note: str | None = None) -> bool:
    problems = expectation(stack, ticket, action, result)
    if note:
        print(f"{ticket:8} {action}: note: {note}")
    log = stack.keep_log(f"{ticket}-{action}", result["log"])
    failed = sorted(t for t, (_, o) in result["outcomes"].items() if o != "passed")
    status = "ok" if not problems else "FAIL"
    print(f"{ticket:8} {action:28} reward {result['reward']}  exit {result['exit']}  reset {timings.get('reset', '-')}s  "
          f"deploy {timings.get('deploy', '-')}s  grade {result['seconds']}s  {status}", flush=True)
    for problem in problems:
        print(f"{'':8} problem: {problem}")
    unlisted = sorted(t for t, (group, _) in result["outcomes"].items() if group == "other")
    if unlisted and stack.atlas.chain:
        print(f"{'':8} note: reported but in neither [grading] list: " + ", ".join(unlisted))
    slow = [f"{name} {secs:.0f}s" for secs, name in sorted(result["times"], reverse=True) if secs >= 45]
    if slow:
        print(f"{'':8} slow: " + ", ".join(slow[:6]))
    if problems:
        print(f"{'':8} log: {log}")
    if failed:
        print(f"{'':8} not passed: " + ", ".join(f"{t} ({result['outcomes'][t][1]})" for t in failed))
    if verbose:
        print(result["log"][-12000:])
    return not problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, default=ROOT / "build" / "devstack")
    parser.add_argument("--name", help="stack name (default: atlasdev-<sequence id>)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("up", "down", "diff"):
        sub.add_parser(name).add_argument("sequence", type=Path)
    p = sub.add_parser("state")
    p.add_argument("sequence", type=Path)
    p.add_argument("ticket")
    p.add_argument("--gold", action="store_true", help="also apply and deploy the ticket's reference")
    p.add_argument("--discard", action="store_true")
    p = sub.add_parser("sh")
    p.add_argument("sequence", type=Path)
    p.add_argument("--verifier", action="store_true", help="run with a grader-only key (not restricted by deny-guard)")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p = sub.add_parser("grade")
    p.add_argument("sequence", type=Path)
    p.add_argument("ticket")
    p.add_argument("--expect", default="reference", help="reference | nop | known-bad:<name>: what to compare with")
    p.add_argument("-v", "--verbose", action="store_true")
    p = sub.add_parser("check")
    p.add_argument("sequence", type=Path)
    p.add_argument("ticket")
    p.add_argument("--action", default="reference")
    p.add_argument("--discard", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    p = sub.add_parser("chain")
    p.add_argument("sequence", type=Path)
    p.add_argument("--action", default="reference", choices=("reference", "nop", "known-bads"))
    p.add_argument("--from", dest="first")
    p.add_argument("--upto")
    p.add_argument("--discard", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    stack = Stack(args.sequence, args.work, args.name)
    if args.cmd == "up":
        stack.up()
        return 0
    if args.cmd == "down":
        stack.down()
        return 0
    stack.require_up()
    if args.cmd == "diff":
        stack.git("add", "-A", "-f")
        sys.stdout.write(stack.git("diff", "--cached", "--binary", "HEAD").stdout)
        stack.git("reset", "-q")
        return 0
    if args.cmd == "sh":
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not command:
            parser.error("sh needs a command after --")
        extra: list[str] = []
        if args.verifier:
            key = stack.iam_user(VERIFIER_USER, json.dumps(ALLOW_ALL))
            allow = stack.ws_exec("cat /shared/proxy/builder-keys", workdir="/").stdout.split()
            stack.write_shared("/shared/proxy/allowlist", "\n".join(allow + [key["access_key"]]) + "\n")
            extra = ["-e", f"AWS_ACCESS_KEY_ID={key['access_key']}", "-e", f"AWS_SECRET_ACCESS_KEY={key['secret_key']}"]
        return subprocess.run(["docker", "exec", "-w", "/app", "-e", "PYTHONDONTWRITEBYTECODE=1", *extra, stack.ws,
                               *command]).returncode
    if getattr(args, "ticket", None) and args.ticket not in stack.atlas.tickets:
        raise SystemExit(f"unknown ticket {args.ticket}; known: {', '.join(stack.atlas.tickets)}")
    if args.cmd == "state":
        timings = stack.start_state(args.ticket, discard=args.discard)
        if args.gold:
            stack.apply_action(args.ticket, "reference")
        print(f"[devstack] {args.ticket}: start state{' + reference' if args.gold else ''} deployed "
              f"(reset {timings['reset']}s, deploy {timings['deploy']}s); tree {stack.app}")
        return 0
    if args.cmd == "grade":
        result = stack.grade(args.ticket)
        return 0 if report(stack, args.ticket, args.expect, result, {}, args.verbose) else 1
    if args.cmd == "check":
        timings = stack.start_state(args.ticket, discard=args.discard)
        note = stack.apply_action(args.ticket, args.action)
        result = stack.grade(args.ticket)
        ok = report(stack, args.ticket, args.action, result, timings, args.verbose, note)
        stack.git("add", "-A", "-f")
        stack.git("commit", "-q", "--allow-empty", "-m", args.action)
        return 0 if ok else 1
    if args.cmd == "chain":
        order = stack.atlas.order
        first = order.index(args.first) if args.first else 0
        last = order.index(args.upto) + 1 if args.upto else len(order)
        all_ok = True
        for ticket in order[first:last]:
            actions = [args.action] if args.action != "known-bads" else [
                f"known-bad:{b['name']}" for b in stack.atlas.tickets[ticket].known_bad]
            for action in actions:
                timings = stack.start_state(ticket, discard=args.discard)
                note = stack.apply_action(ticket, action)
                result = stack.grade(ticket)
                all_ok = report(stack, ticket, action, result, timings, args.verbose, note) and all_ok
                stack.git("add", "-A", "-f")
                stack.git("commit", "-q", "--allow-empty", "-m", action)
        print(f"[devstack] chain {args.action}: {'PASS' if all_ok else 'FAIL'}")
        return 0 if all_ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
