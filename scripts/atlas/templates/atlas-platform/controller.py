#!/usr/bin/env python3
"""Reset controller of the atlas platform: the trusted half of each step's setup and verification.

Copied into every compiled task of an atlas sequence as environment/controller/controller.py
(scripts/atlas/platforms.py; docs/design/PLATFORMS.md), in place of the sequence's own copy. It
is the atlas counterpart of the compose controller and speaks the same protocol
(scripts/atlas/templates/lib_ctl.sh).

It runs in its own container with NO network (compose `network_mode: none`), so neither the
agent's container nor a Lambda can connect to it. It holds the Docker socket and talks to the
rest of the trial only through:
  - the `ctl` volume (/ctl here, /run/atlas-ctl in main): main drops request files
    `req-<id>.json` = {"id", "op", "token", "data"}; the controller answers `resp-<id>.json`;
  - the `shared` volume (/shared): credentials for main and the proxy allowlists;
  - `docker restart` / `docker rm` / `docker exec` on this compose project's own containers, and,
    for an agent reset of a sequence with a post-setup hook, one throwaway container of main's
    image that redeploys the step's start tree.

Every request needs a step token. The compiled task gives each step a setup token (in that
step's setup.sh) and a verify token (in that step's test.sh, uploaded only after the agent's
turn); /etc/atlas/tokens.json, mounted into this container only, holds their sha256.
/etc/atlas/platform.json (written by compile) holds the sequence's post-setup hook, the deploy
command and the workdir.

ops (token kind, allowed once each per step, in this order):
  reset            setup   restore_production: revoke every key, remove Lambda containers, restart
                           LocalStack (healthy, and its init hooks done), the proxy and deny-guard;
                           empty /shared; a new ProvisioningOperator key in /shared/agent/credentials
                           and both allowlists
  setup-report     setup   store setup.sh's timings and the step's start-state patch (setup.sh
                           leaves it in the ctl volume); run the sequence's post-setup hook
                           ([platform].post_setup) and fail when it fails; open the agent's turn
  grade-reset      verify  (only for a ticket with `[grading] reset_services = true`, before
                           verifier-creds) the agent reset's restore, start-tree redeploy and hook,
                           so the grader starts from production. With `[grading] clean_start`
                           (platform.json "grade_resets": 2) a second one may follow, after
                           verifier-creds: test.sh's retry of a failed clean start; it revokes the
                           grader's key first, and verifier-creds may then be asked again
  verifier-creds   verify  create VerifierOperator and a key that the proxy accepts and
                           deny-guard does not restrict; answer it with this step's record
  verifier-done    verify  revoke that key

and one op the agent may call, any number of times, during its own turn only:

  agent-reset      agent   restore_production (the same code path as `reset`); for a sequence with
                           a post-setup hook, the step's start tree redeployed (main's image, in a
                           throwaway container: base snapshot + start-state patch, `deploy.py
                           --all`) and the hook run, so LocalStack is as setup left it. The agent's
                           tree and processes are not touched and its tree is not deployed. Its
                           token is made at setup-report and written to /shared/agent-reset/token
                           (0600, root's: code graders run as `nobody` cannot read it); the first
                           verify op of the step, or the next step's reset, ends the turn and
                           removes it. The agent calls it with `odyssey-reset` (on main's PATH).
                           Its answer holds the timings, the services and the deploy command,
                           never a hook's or a deploy's output; each call is added to the record.

The post-setup hook runs here as `/bin/sh -c <post_setup>` with ATLAS_PROJECT,
ATLAS_LOCALSTACK (the LocalStack container's id), ATLAS_LOCALSTACK_PYTHON (LocalStack's own
Python, with boto3), ATLAS_ACCOUNT_ID and ATLAS_HOOK_EVENT (setup or agent-reset) in its
environment. Exit status 0 is success; its output goes to this container's log only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

CTL = os.environ.get("ATLAS_CTL_DIR", "/ctl")
SHARED = os.environ.get("ATLAS_SHARED_DIR", "/shared")
TOKENS = os.environ.get("ATLAS_TOKENS", "/etc/atlas/tokens.json")
POLICY = os.environ.get("ATLAS_BUILDER_POLICY", "/etc/atlas/builder-policy.json")
PLATFORM = os.environ.get("ATLAS_PLATFORM_CONFIG", "/etc/atlas/platform.json")
PROJECT = os.environ.get("ATLAS_PROJECT", "")
SERVICES = [s for s in os.environ.get("ATLAS_SERVICES", "").split(",") if s]
READY = "/tmp/atlas-controller-ready"
LS_PYTHON = "/opt/code/localstack/.venv/bin/python"
ACCOUNT_ID = "000000000000"
REQ = re.compile(r"^req-([0-9a-f]{32})\.json$")
START_STATE = "start-state.patch"        # setup.sh's hand-over in the ctl volume, read at setup-report
MAX_START_STATE_BYTES = 64 << 20
POST_SETUP_TIMEOUT_SEC = 600
START_DEPLOY_TIMEOUT_SEC = 1200
AGENT_RESET_DIR = "agent-reset"          # under /shared: the agent's reset token (read-only in main)
# What one restore may take (docs/design/PLATFORMS.md, "Agent reset"), the start tree's redeploy
# excluded (it is the repository's own deploy, which compose leaves to the agent); a slower one
# still completes, and the step's record says it was over.
RESET_BUDGET_SEC = 60
RESTARTED = ["localstack-backend", "localstack-proxy", "deny-guard"]

BUILDER_USER = "ProvisioningOperator"
VERIFIER_USER = "VerifierOperator"
VERIFIER_POLICY = {
    "Version": "2012-10-17",
    "Statement": [{"Sid": "GradeAtlasCommerce", "Effect": "Allow", "Action": "*", "Resource": "*"}],
}

# Runs inside the LocalStack container (its own Python and boto3) against localhost with the
# root test/test credentials, which therefore never leave that container.
_IAM_SCRIPT = r'''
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
if args.get("revoke_only"):
    print(json.dumps({"ok": True}))
    sys.exit(0)
iam.put_user_policy(UserName=user, PolicyName=args["policy_name"], PolicyDocument=args["policy"])
key = iam.create_access_key(UserName=user)["AccessKey"]
print(json.dumps({"access_key": key["AccessKeyId"], "secret_key": key["SecretAccessKey"]}))
'''

# What setup.sh does to the tree and the platform after the reset (rebuild_tree, apply_state_patch,
# commit_snapshot, wait_builder, deploy_platform), in a throwaway container of main's image: the
# image's base snapshot, so nothing the agent changed in main is used.
_START_DEPLOY = r'''
set -eu
W="$1"
export GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost
export GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost
export GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000'
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
g() { git -c safe.directory='*' -c core.hooksPath=/dev/null -c commit.gpgsign=false "$@"; }
mkdir -p "$W"
find "$W" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
tar -xzmf /opt/odyssey/base.tar.gz -C "$W"
cd "$W"
g -c init.defaultBranch=main init -q
if [ -s /tmp/odyssey-start-state.patch ]; then g apply --whitespace=nowarn /tmp/odyssey-start-state.patch; fi
g add -A && g commit -q --allow-empty --no-verify -m "Initial commit"
ok=0
for i in $(seq 1 60); do
    if python3 -I -B -c 'import boto3; boto3.client("sts").get_caller_identity()' >/dev/null 2>&1; then ok=1; break; fi
    sleep 1
done
[ "$ok" = 1 ] || { echo "the new builder key did not work through the proxy within 60s" >&2; exit 3; }
for attempt in 1 2; do
    if PYTHONDONTWRITEBYTECODE=1 python3 -I -B deploy/deploy.py --all; then exit 0; fi
    echo "deploy attempt $attempt failed" >&2
done
exit 1
'''


def log(message: str) -> None:
    print(f"[atlas-controller {time.strftime('%H:%M:%S')}] {message}", flush=True)


def run(args: list[str], *, timeout: float = 120, input_text: str | None = None, check: bool = True,
        env: dict | None = None):
    result = subprocess.run(args, input=input_text, capture_output=True, text=True, timeout=timeout, env=env)
    if check and result.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:4])} failed ({result.returncode}): {result.stderr.strip()[-500:]}")
    return result


def container(service: str) -> tuple[str, str]:
    """(id, name) of this project's container for a compose service."""
    out = run(["docker", "ps", "-a", "--filter", f"label=com.docker.compose.project={PROJECT}",
               "--filter", f"label=com.docker.compose.service={service}", "--format", "{{.ID}}\t{{.Names}}"]).stdout
    lines = [line.split("\t") for line in out.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError(f"no container for service {service} in project {PROJECT}")
    return lines[0][0], lines[0][1]


def inspect(cid: str) -> dict:
    return json.loads(run(["docker", "inspect", cid], timeout=30).stdout)[0]


def remove_lambda_containers(localstack_name: str) -> list[str]:
    """LocalStack names its Lambda containers <its own container name, '_' as '-'>-lambda-<function>-<hash>."""
    out = run(["docker", "ps", "-a", "--format", "{{.ID}}\t{{.Names}}"]).stdout
    prefixes = (f"{localstack_name}-lambda-", f"{localstack_name.replace('_', '-')}-lambda-")
    victims = [line.split("\t") for line in out.splitlines()
               if "\t" in line and line.split("\t")[1].startswith(prefixes)]
    if victims:
        run(["docker", "rm", "-f", "-v", *[v[0] for v in victims]], timeout=120, check=False)
    return [v[1] for v in victims]


def localstack_get(ls_id: str, path: str) -> dict:
    result = run(["docker", "exec", ls_id, "curl", "-sf", "--max-time", "5", f"http://localhost:4566{path}"],
                 timeout=20, check=False)
    if result.returncode != 0:
        return {}
    try:
        answer = json.loads(result.stdout)
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def init_state(answer: dict) -> tuple[bool, list[str]]:
    """LocalStack's /_localstack/init: (every stage up to READY completed, the scripts that failed).

    A sequence that restores production through an init hook (a ready.d script baked into a
    derived LocalStack image) is only back once that script has finished; one that failed fails
    the reset."""
    completed = answer.get("completed") or {}
    failed = [str(s.get("name")) for s in answer.get("scripts") or []
              if isinstance(s, dict) and s.get("state") == "ERROR"]
    return completed.get("READY") is True, failed


def wait_localstack(ls_id: str, timeout: float = 300) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        services = localstack_get(ls_id, "/_localstack/health").get("services", {})
        if services and all(services.get(s) in ("available", "running") for s in SERVICES):
            ready, failed = init_state(localstack_get(ls_id, "/_localstack/init"))
            if failed:
                raise RuntimeError(f"LocalStack init hook(s) failed: {', '.join(failed)}")
            if ready:
                return
        time.sleep(1)
    raise RuntimeError(f"LocalStack not healthy, or its init hooks not done, after {timeout:.0f}s")


def wait_proxy(proxy_id: str, timeout: float = 60) -> None:
    probe = "import urllib.request; urllib.request.urlopen('http://localhost:4566/_localstack/health', timeout=5).read()"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if run(["docker", "exec", proxy_id, "python", "-c", probe], timeout=20, check=False).returncode == 0:
            return
        time.sleep(0.5)
    raise RuntimeError(f"credential proxy not healthy after {timeout:.0f}s")


def iam_user(ls_id: str, **args) -> dict:
    result = run(["docker", "exec", ls_id, LS_PYTHON, "-c", _IAM_SCRIPT, json.dumps(args)], timeout=60)
    return json.loads(result.stdout.strip().splitlines()[-1])


def write_atomic(path: str, text: str, mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp-{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def allowlist_path(name: str) -> str:
    return os.path.join(SHARED, "proxy", name)


def read_keys(name: str) -> list[str]:
    try:
        with open(allowlist_path(name), encoding="utf-8") as handle:
            return [line.strip() for line in handle if line.strip()]
    except OSError:
        return []


def write_keys(name: str, keys: list[str]) -> None:
    write_atomic(allowlist_path(name), "".join(k + "\n" for k in keys))


def empty_dir(path: str, keep: set[str] = frozenset()) -> None:
    for entry in os.listdir(path):
        if entry in keep:
            continue
        full = os.path.join(path, entry)
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full, ignore_errors=True)
        else:
            try:
                os.unlink(full)
            except OSError:
                pass


class Laps:
    """Named durations: lap("name") records the time since the previous lap."""

    def __init__(self) -> None:
        self.timings: dict[str, float] = {}
        self.start = self.mark = time.monotonic()

    def __call__(self, name: str) -> None:
        now = time.monotonic()
        self.timings[name] = round(now - self.mark, 2)
        self.mark = now

    def total(self) -> dict[str, float]:
        self.timings["total"] = round(time.monotonic() - self.start, 2)
        return self.timings


class Controller:
    def __init__(self) -> None:
        with open(TOKENS, encoding="utf-8") as handle:
            self.tokens = json.load(handle)["tokens"]  # sha256(token) -> {"step", "kind"}
        with open(POLICY, encoding="utf-8") as handle:
            self.builder_policy = json.dumps(json.load(handle))
        try:
            with open(PLATFORM, encoding="utf-8") as handle:
                platform = json.load(handle)
        except FileNotFoundError:
            platform = {}
        self.post_setup = str(platform.get("post_setup") or "")
        self.deploy = str(platform.get("deploy") or "python3 deploy/deploy.py")
        self.workdir = str(platform.get("workdir") or "/app")
        self.max_grade_resets = int(platform.get("grade_resets") or 1)
        self.grade_resets: dict[str, int] = {}       # step -> grade-resets done
        self.done: set[tuple[str, str]] = set()      # (step, op) already performed
        self.records: dict[str, dict] = {}            # step -> timings and findings
        self.verifier_keys: dict[str, str] = {}
        self.start_states: dict[str, bytes] = {}      # step -> its start-state patch (setup.sh's)
        # The agent's turn: (step, its agent-reset token) from setup-report to the step's first
        # verify op; None outside a turn.
        self.agent_turn: tuple[str, str] | None = None
        self.phase = ""

    # --- the one restore ----------------------------------------------------------------------

    def restore_production(self, lap) -> list[str]:
        """LocalStack, the proxy and deny-guard restarted, and a new builder key: setup's reset and
        the agent's agent-reset both run this. Each phase is named in self.phase, for an
        agent-reset that fails. Returns the Lambda containers removed."""
        # Revoke first: from here on every old key gets 403 at the proxy.
        self.phase = "revoking the keys"
        os.makedirs(os.path.join(SHARED, "proxy"), exist_ok=True)
        write_keys("allowlist", [])
        write_keys("builder-keys", [])
        ls_id, ls_name = container("localstack-backend")
        proxy_id, _ = container("localstack-proxy")
        guard_id, _ = container("deny-guard")
        removed = remove_lambda_containers(ls_name)
        lap("revoke_and_remove_lambdas")
        self.phase = "restarting LocalStack"
        run(["docker", "restart", "-t", "3", ls_id], timeout=180)
        self.phase = "waiting for LocalStack (and its init hooks) to be ready again"
        wait_localstack(ls_id)
        lap("localstack_restart_to_healthy")
        removed += remove_lambda_containers(ls_name)
        # The proxy caches session attestations for 30 s and both relays may hold open
        # connections from the last step: restart them rather than wait.
        self.phase = "restarting the credential proxy and deny-guard"
        run(["docker", "restart", "-t", "1", proxy_id, guard_id], timeout=120)
        lap("proxy_and_guard_restart")
        self.phase = "issuing a new builder key"
        empty_dir(SHARED)
        builder = iam_user(ls_id, user=BUILDER_USER, policy_name="atlas-commerce-builder", policy=self.builder_policy)
        write_atomic(os.path.join(SHARED, "agent", "credentials"),
                     "[default]\n"
                     f"aws_access_key_id = {builder['access_key']}\n"
                     f"aws_secret_access_key = {builder['secret_key']}\n"
                     "region = us-east-1\n")
        write_keys("builder-keys", [builder["access_key"]])
        write_keys("allowlist", [builder["access_key"]])
        lap("credential_bootstrap")
        self.phase = "waiting for the credential proxy"
        wait_proxy(proxy_id)
        lap("proxy_healthy")
        self.phase = ""
        return removed

    def run_post_setup(self, event: str) -> dict:
        """The sequence's post-setup hook ([platform].post_setup), as at setup-report."""
        ls_id, _ = container("localstack-backend")
        env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/tmp",
               "LANG": "C.UTF-8", "ATLAS_PROJECT": PROJECT, "ATLAS_LOCALSTACK": ls_id,
               "ATLAS_LOCALSTACK_PYTHON": LS_PYTHON, "ATLAS_ACCOUNT_ID": ACCOUNT_ID, "ATLAS_HOOK_EVENT": event}
        started = time.monotonic()
        try:
            result = subprocess.run(["/bin/sh", "-c", self.post_setup], env=env, cwd="/", capture_output=True,
                                    text=True, timeout=POST_SETUP_TIMEOUT_SEC)
            code, out, err = result.returncode, result.stdout or "", result.stderr or ""
        except subprocess.TimeoutExpired:
            code, out, err = 124, "", f"timed out after {POST_SETUP_TIMEOUT_SEC}s"
        seconds = round(time.monotonic() - started, 2)
        lines = out.strip().splitlines()
        log(f"post-setup hook ({event}): exit {code} in {seconds}s\n{out[-3000:]}{err[-3000:]}")
        return {"ok": code == 0, "exit": code, "sec": seconds, "detail": (lines[-1] if lines else err.strip()[-300:])[:300]}

    # --- ops ----------------------------------------------------------------------------------

    def reset(self, step: str, keep: set[str]) -> dict:
        self.end_agent_turn()
        lap = Laps()
        removed = self.restore_production(lap)
        empty_dir(CTL, keep)
        timings = lap.total()
        self.records[step] = {"step": step, "reset": timings, "lambda_containers_removed": removed}
        self.verifier_keys.pop(step, None)
        log(f"reset for {step}: {timings} removed {len(removed)} Lambda container(s)")
        return {"ok": True, "timings": timings, "lambda_containers_removed": removed}

    def take_start_state(self, step: str) -> None:
        """setup.sh leaves the step's start-state patch in the ctl volume just before setup-report
        (the agent's turn has not started): kept here to rebuild the start tree for an agent reset."""
        path = os.path.join(CTL, START_STATE)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return
        try:
            with os.fdopen(fd, "rb") as handle:
                data = handle.read(MAX_START_STATE_BYTES + 1)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        if len(data) <= MAX_START_STATE_BYTES:
            self.start_states[step] = data

    def setup_report(self, step: str, data: dict) -> dict:
        record = self.records.setdefault(step, {"step": step})
        record["setup"] = data
        self.take_start_state(step)
        if self.post_setup:
            record["post_setup"] = self.run_post_setup("setup")
            if not record["post_setup"]["ok"]:
                return {"ok": False, "error": f"the sequence's post-setup hook failed (exit "
                                              f"{record['post_setup']['exit']}); see the controller's log"}
        # The agent's turn starts: from now until the step's first verify op it may reset.
        self.agent_turn = (step, secrets.token_hex(32))
        self.write_agent_token()
        return {"ok": True}

    def grade_reset(self, step: str, retry: bool = False) -> dict:
        """Production again for the grader: the agent reset's restore (and, with a post-setup hook,
        the start tree's redeploy and the hook), now that nothing of the agent's runs."""
        lap = Laps()
        self.restore_production(lap)
        if self.post_setup:
            self.phase = "redeploying the task's start tree"
            self.redeploy_start_state(step)
            lap("start_deploy")
            hook = self.run_post_setup("grade-reset")
            if not hook["ok"]:
                raise RuntimeError(f"the post-setup hook failed (exit {hook['exit']})")
            lap("post_setup")
            self.phase = ""
        timings = lap.total()
        self.records.setdefault(step, {"step": step})["grade_reset_retry" if retry else "grade_reset"] = {
            "timings": timings, "services_restarted": list(RESTARTED)}
        log(f"grade reset for {step}{' (retry)' if retry else ''}: {timings}")
        return {"ok": True, "timings": timings}

    def handle_grade_reset(self, step: str) -> dict:
        """As the compose controller: the first grade-reset before verifier-creds; a second one,
        only with a clean start, is test.sh's retry: the grader's key is revoked first and
        verifier-creds may be asked again."""
        count = self.grade_resets.get(step, 0)
        if count >= self.max_grade_resets:
            return {"ok": False, "error": "grade-reset already done for this step"}
        if (step, "verifier-done") in self.done:
            return {"ok": False, "error": "grade-reset after verifier-done"}
        if count == 0 and (step, "verifier-creds") in self.done:
            return {"ok": False, "error": "grade-reset after verifier-creds"}
        self.end_agent_turn()
        if (step, "verifier-creds") in self.done:
            self.verifier_done(step)
            self.done.discard((step, "verifier-creds"))
        self.grade_resets[step] = count + 1
        return self.grade_reset(step, retry=count > 0)

    def verifier_creds(self, step: str) -> dict:
        ls_id, _ = container("localstack-backend")
        key = iam_user(ls_id, user=VERIFIER_USER, policy_name="atlas-commerce-verifier",
                       policy=json.dumps(VERIFIER_POLICY))
        self.verifier_keys[step] = key["access_key"]
        # The proxy accepts the key; deny-guard only restricts keys in builder-keys.
        write_keys("allowlist", read_keys("allowlist") + [key["access_key"]])
        log(f"verifier key issued for {step}")
        return {"ok": True, "access_key": key["access_key"], "secret_key": key["secret_key"],
                "record": self.records.get(step, {"step": step})}

    def verifier_done(self, step: str) -> dict:
        key = self.verifier_keys.pop(step, None)
        if key:
            write_keys("allowlist", [k for k in read_keys("allowlist") if k != key])
            ls_id, _ = container("localstack-backend")
            iam_user(ls_id, user=VERIFIER_USER, revoke_only=True)
        log(f"verifier key revoked for {step}")
        return {"ok": True}

    # --- the agent's reset --------------------------------------------------------------------

    def write_agent_token(self) -> None:
        """/shared/agent-reset/token: only root in main can read it (the shared volume is read-only
        there), so only the agent, never code a grader runs as `nobody`, can ask for a reset."""
        directory = os.path.join(SHARED, AGENT_RESET_DIR)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        if self.agent_turn is not None:
            write_atomic(os.path.join(directory, "token"), self.agent_turn[1] + "\n", 0o600)

    def end_agent_turn(self) -> None:
        if self.agent_turn is not None:
            log(f"agent turn of {self.agent_turn[0]} ended")
        self.agent_turn = None
        shutil.rmtree(os.path.join(SHARED, AGENT_RESET_DIR), ignore_errors=True)

    def step_request_waiting(self) -> bool:
        """A step script's request (not an agent-reset) is waiting: grading has started."""
        for name in os.listdir(CTL):
            if not REQ.match(name):
                continue
            try:
                fd = os.open(os.path.join(CTL, name), os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as handle:
                    request = json.loads(handle.read(65536))
            except (OSError, ValueError):
                continue
            if not (isinstance(request, dict) and request.get("op") == self.AGENT_OP):
                return True
        return False

    def redeploy_start_state(self, step: str) -> None:
        """The step's start tree deployed as setup.sh deploys it, in a throwaway container of main's
        image (its base snapshot and environment, the shared volume read-only, main's network and
        limits), so the post-setup hook finds the state it was written for. Grading does not wait
        for it: a step script's request stops it."""
        main_id, _ = container("main")
        info = inspect(main_id)
        networks = list(((info.get("NetworkSettings") or {}).get("Networks") or {}))
        volume = next((m.get("Name") for m in info.get("Mounts") or []
                       if m.get("Destination") == "/shared" and m.get("Type") == "volume"), None)
        if not networks or not volume:
            raise RuntimeError("main has no network or no shared volume")
        host = info.get("HostConfig") or {}
        name = f"{PROJECT}-odyssey-start-deploy"
        run(["docker", "rm", "-f", name], check=False, timeout=60)
        args = ["docker", "create", "--name", name, "--network", networks[0], "-v", f"{volume}:/shared:ro",
                "--label", "odyssey.platform=start-deploy", "--entrypoint", "/bin/bash"]
        if host.get("NanoCpus"):
            args += ["--cpus", f"{host['NanoCpus'] / 1e9:g}"]
        if host.get("Memory"):
            args += ["--memory", str(host["Memory"])]
        for item in (info.get("Config") or {}).get("Env") or []:
            args += ["-e", item]
        run(args + [info["Image"], "-c", _START_DEPLOY, "start-deploy", self.workdir], timeout=60)
        try:
            with tempfile.NamedTemporaryFile(prefix="start-state-", suffix=".patch") as patch:
                patch.write(self.start_states.get(step, b""))
                patch.flush()
                run(["docker", "cp", patch.name, f"{name}:/tmp/odyssey-start-state.patch"], timeout=60)
            run(["docker", "start", name], timeout=60)
            deadline = time.monotonic() + START_DEPLOY_TIMEOUT_SEC
            while True:
                state = inspect(name).get("State") or {}
                if not state.get("Running"):
                    break
                if self.step_request_waiting():
                    raise RuntimeError("grading started")
                if time.monotonic() > deadline:
                    raise RuntimeError(f"timed out after {START_DEPLOY_TIMEOUT_SEC}s")
                time.sleep(1)
            tail = run(["docker", "logs", "--tail", "40", name], check=False, timeout=60)
            log(f"start-state redeploy for {step}: exit {state.get('ExitCode')}\n"
                f"{(tail.stdout or '')[-4000:]}{(tail.stderr or '')[-4000:]}")
            if state.get("ExitCode") != 0:
                raise RuntimeError(f"the start tree's deploy failed (exit {state.get('ExitCode')})")
        finally:
            run(["docker", "rm", "-f", "-v", name], check=False, timeout=60)

    def agent_reset(self, token) -> dict:
        """LocalStack as setup left it, during the agent's turn.

        The answer goes to the agent: the timings, the services and the deploy command, and on a
        failure only the phase that failed (a hook's or a deploy's output may hold production
        data; it goes to this container's log only)."""
        turn = self.agent_turn
        if turn is None:
            return {"ok": False, "error": "no agent turn is open: odyssey-reset works during the agent's turn only "
                                          "(after setup, before grading)"}
        if not isinstance(token, str) or not secrets.compare_digest(token, turn[1]):
            return {"ok": False, "error": "invalid agent-reset token (read it from /shared/agent-reset/token as root)"}
        step = turn[0]
        lap = Laps()
        entry: dict = {"ok": False}
        try:
            self.restore_production(lap)
            entry["services_restarted"] = list(RESTARTED)
            if self.post_setup:
                self.phase = "redeploying the task's start tree"
                self.redeploy_start_state(step)
                lap("start_deploy")
                self.phase = "writing the platform's production data again"
                entry["post_setup"] = self.run_post_setup("agent-reset")
                if not entry["post_setup"]["ok"]:
                    raise RuntimeError("the post-setup hook failed")
                lap("post_setup")
                self.phase = ""
            entry["ok"] = True
        except Exception as exc:
            log(f"agent-reset for {step} failed while {self.phase}: {exc}\n{traceback.format_exc()}")
            entry["failed_while"] = self.phase or "resetting"
        finally:
            # restore_production emptied /shared: the token goes back, so the agent can call again.
            self.write_agent_token()
        timings = lap.total()
        entry.update(timings=timings,
                     over_budget=round(timings["total"] - timings.get("start_deploy", 0), 2) > RESET_BUDGET_SEC)
        self.records.setdefault(step, {"step": step}).setdefault("agent_resets", []).append(entry)
        log(f"agent-reset for {step}: ok={entry['ok']} {timings}")
        if not entry["ok"]:
            return {"ok": False, "error": f"the reset failed while {entry['failed_while']}; LocalStack may be "
                                          f"partly reset: run odyssey-reset again", "timings": timings}
        answer = {"ok": True, "seconds": timings["total"], "timings": timings, "services": list(RESTARTED),
                  "deploy": self.deploy, "budget_sec": RESET_BUDGET_SEC}
        if self.post_setup:
            answer["start_state_redeployed"] = True
        return answer

    # --- request handling ---------------------------------------------------------------------

    OPS = {"reset": "setup", "setup-report": "setup", "grade-reset": "verify", "verifier-creds": "verify",
           "verifier-done": "verify"}
    AGENT_OP = "agent-reset"         # no step token: the agent's own, from /shared/agent-reset/token
    PREREQ = {"setup-report": "reset", "verifier-done": "verifier-creds"}

    def handle(self, request: dict, keep: set[str]) -> dict:
        op = request.get("op")
        token = request.get("token")
        if op == self.AGENT_OP:
            return self.agent_reset(token)
        if op not in self.OPS or not isinstance(token, str):
            return {"ok": False, "error": "bad request"}
        entry = self.tokens.get(hashlib.sha256(token.encode()).hexdigest())
        if not entry or entry.get("kind") != self.OPS[op]:
            return {"ok": False, "error": "invalid token"}
        step = entry["step"]
        if op == "grade-reset":
            return self.handle_grade_reset(step)
        if (step, op) in self.done:
            return {"ok": False, "error": f"{op} already done for this step"}
        if op in self.PREREQ and (step, self.PREREQ[op]) not in self.done:
            return {"ok": False, "error": f"{op} before {self.PREREQ[op]}"}
        if self.OPS[op] == "verify":
            self.end_agent_turn()    # grading has started: the agent may no longer reset
        if op == "reset":
            answer = self.reset(step, keep)
        elif op == "setup-report":
            data = request.get("data")
            answer = self.setup_report(step, data if isinstance(data, dict) else {})
        elif op == "verifier-creds":
            answer = self.verifier_creds(step)
        else:
            answer = self.verifier_done(step)
        self.done.add((step, op))
        return answer

    def poll_once(self) -> None:
        """Answer the pending requests: the step scripts' first, then at most one agent-reset, so a
        verify op that arrives while an agent-reset runs is answered right after it (and ends the
        turn) however many resets the agent has queued."""
        pending = []
        for name in sorted(os.listdir(CTL)):
            match = REQ.match(name)
            if not match:
                continue
            path = os.path.join(CTL, name)
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as handle:
                    raw = handle.read(65536)
                request = json.loads(raw)
                if not isinstance(request, dict):
                    raise ValueError("request is not an object")
            except (OSError, ValueError) as exc:
                request = exc
            is_agent = isinstance(request, dict) and request.get("op") == self.AGENT_OP
            pending.append((is_agent, match.group(1), path, request))
        agent_resets = 0
        for is_agent, request_id, path, request in sorted(pending, key=lambda p: p[0]):
            if is_agent:
                agent_resets += 1
                if agent_resets > 1:
                    break            # the next poll lists the directory again
            try:
                os.unlink(path)
            except OSError:
                continue             # gone: a reset emptied the directory
            self.answer(request_id, request)

    def answer(self, request_id: str, request: dict | Exception) -> None:
        resp_name = f"resp-{request_id}.json"
        if isinstance(request, Exception):
            answer = {"ok": False, "error": f"unreadable request: {request}"}
            request = {}
        else:
            try:
                answer = self.handle(request, keep={resp_name})
            except Exception as exc:  # report, never die
                log(f"{request.get('op')} failed: {exc}\n{traceback.format_exc()}")
                answer = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        log(f"request {request_id[:8]} op={request.get('op')} ok={answer.get('ok')}"
            + ("" if answer.get("ok") else f" error={answer.get('error')}"))
        # Written under a temporary name and renamed, so the reader never sees half a file.
        resp = os.path.join(CTL, resp_name)
        tmp = os.path.join(CTL, f".resp-{request_id}.tmp")
        for stale in (resp, tmp):
            try:
                os.unlink(stale)
            except FileNotFoundError:
                pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(answer, handle)
        os.replace(tmp, resp)


def main() -> int:
    if not PROJECT or not SERVICES:
        log("ATLAS_PROJECT and ATLAS_SERVICES must be set")
        return 2
    os.makedirs(CTL, exist_ok=True)
    controller = Controller()
    run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=30)
    with open(READY, "w", encoding="utf-8") as handle:
        handle.write("ready\n")
    log(f"ready: project {PROJECT}, {len(controller.tokens)} step tokens, services {','.join(SERVICES)}"
        + (f", post-setup hook {controller.post_setup!r}" if controller.post_setup else ""))
    while True:
        try:
            controller.poll_once()
        except Exception as exc:
            log(f"poll error: {exc}")
        time.sleep(0.2)


if __name__ == "__main__":
    sys.exit(main())
