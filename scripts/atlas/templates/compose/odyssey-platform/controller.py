#!/usr/bin/env python3
"""Reset controller of the compose platform: the trusted half of each step's setup and verification.

Copied into every compiled task as environment/odyssey-platform/ (scripts/atlas/platforms.py;
docs/design/PLATFORMS.md). It is the compose counterpart of the atlas controller and speaks the
same protocol (scripts/atlas/templates/lib_ctl.sh).

It runs in its own container with NO network (compose `network_mode: none`), so neither the
agent's container nor a service can connect to it. It holds the Docker socket and talks to the
rest of the trial only through:
  - the `ctl` volume (/ctl here, /run/atlas-ctl in main): main drops request files
    `req-<id>.json` = {"id", "op", "token", "data"}; the controller answers `resp-<id>.json`;
  - the `shared` volume (/shared here, read-only in main): the agent's identity, /shared/agent/;
  - `docker restart` / `docker inspect` of this compose project's containers, and whatever the
    sequence's credentials hook does with `docker exec`.

Every request needs a step token. The compiled task gives each step a setup token (in that
step's setup.sh) and a verify token (in that step's test.sh, uploaded only after the agent's
turn); /etc/odyssey/tokens.json, mounted into this container only, holds their sha256.

ops (token kind, allowed once each per step, in this order):
  reset           setup   empty /shared; restart every service listed in /etc/odyssey/platform.json
                          ("reset"; each keeps its state on tmpfs, so a restart is a reset) and wait
                          until each is healthy by a check that ran after the restart; issue a new
                          builder identity and write it to /shared/agent/
  setup-report    setup   store setup.sh's own timings for the verifier to collect
  grade-reset     verify  (only for a ticket with `[grading] reset_services = true`, before
                          verifier-creds) the same restart and a new builder identity, so the
                          grader starts from the services' image state. With `[grading]
                          clean_start` (platform.json "grade_resets": 2) a second one may follow,
                          after verifier-creds: test.sh's retry of a failed clean start; it revokes
                          the grader's identity first, and verifier-creds may then be asked again
  verifier-creds  verify  issue a grader-only identity; answer its files and this step's record
  verifier-done   verify  revoke that identity

and one op the agent may call, any number of times, during its own turn only:

  agent-reset     agent   the same restart and a new builder identity as `reset` (one code path:
                          restore_production), with nothing else: the agent's tree and processes
                          are not touched and nothing is deployed. Its token is made at
                          setup-report and written to /shared/agent-reset/token (0600, root's: the
                          agent is root in main; code that graders run as `nobody` cannot read it);
                          the first verify op of the step, or the next step's reset, ends the turn
                          and removes it. The agent calls it with `odyssey-reset` (on main's PATH,
                          mounted read-only from odyssey-platform/), which prints how long it took.
                          Its answer holds the timings, the services and the deploy command, never
                          a hook's output; each call is added to the step's record.

The sequence's credentials hook (environment/platform/credentials, mounted at
/etc/odyssey-sequence/credentials) is run here as

    credentials issue <builder|verifier> <dir>    put a new identity's files into <dir>
    credentials revoke verifier                   make the grader's identity unusable

with ODYSSEY_SECRET (a new random hex secret for every issue), ODYSSEY_PROJECT,
ODYSSEY_SERVICE_<NAME> (the container id of each compose service; NAME upper-cased, other
characters as '_') and ODYSSEY_HOOK_STATE (a directory only the hook and this controller see,
kept for the whole trial: for a hook that must remember each identity's current secret to
rewrite one auth file holding them all) in its environment, and `odyssey-service` on its PATH
(write a file into a service; signal it to reload). An identity is a directory of plain files
with at least credentials.env (KEY=VALUE lines: everything a client needs to act as that identity).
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
from datetime import datetime

CTL = os.environ.get("ODYSSEY_CTL_DIR", "/ctl")
SHARED = os.environ.get("ODYSSEY_SHARED_DIR", "/shared")
CONFIG_DIR = os.environ.get("ODYSSEY_CONFIG_DIR", "/etc/odyssey")
HOOK = os.environ.get("ODYSSEY_CREDENTIALS_HOOK", "/etc/odyssey-sequence/credentials")
HOOK_STATE = os.environ.get("ODYSSEY_HOOK_STATE", "/var/lib/odyssey-hook")
PROJECT = os.environ.get("ODYSSEY_PROJECT", "")
READY = "/tmp/odyssey-controller-ready"
REQ = re.compile(r"^req-([0-9a-f]{32})\.json$")
FILE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
ENV_LINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
HEALTH_TIMEOUT_SEC = 240
HOOK_TIMEOUT_SEC = 120
MAX_IDENTITY_BYTES = 65536
IDENTITIES = ("builder", "verifier")
AGENT_RESET_DIR = "agent-reset"      # under /shared: the agent's reset token (read-only in main)
# What one restore of the reset services may take (docs/design/PLATFORMS.md, "Agent reset"); a
# slower one still completes, and the step's record says it was over.
RESET_BUDGET_SEC = 60


def log(message: str) -> None:
    print(f"[odyssey-controller {time.strftime('%H:%M:%S')}] {message}", flush=True)


def run(args: list[str], *, timeout: float = 120, check: bool = True, env: dict | None = None,
        cwd: str | None = None) -> subprocess.CompletedProcess:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd)
    if check and result.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:4])} failed ({result.returncode}): {result.stderr.strip()[-500:]}")
    return result


def project_containers() -> dict[str, str]:
    """compose service -> container id, for this project."""
    out = run(["docker", "ps", "-a", "--filter", f"label=com.docker.compose.project={PROJECT}",
               "--format", '{{.ID}}\t{{.Label "com.docker.compose.service"}}']).stdout
    found: dict[str, str] = {}
    for line in out.splitlines():
        if "\t" in line:
            cid, service = line.split("\t", 1)
            found.setdefault(service.strip(), cid.strip())
    return found


def inspect(cid: str) -> dict:
    return json.loads(run(["docker", "inspect", cid], timeout=30).stdout)[0]


def _ts(value: str | None) -> float:
    """Docker's RFC 3339 times (nanoseconds, Z or an offset) as seconds since the epoch."""
    match = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)$", value or "")
    if not match:
        return 0.0
    base, fraction, zone = match.groups()
    stamp = datetime.fromisoformat(f"{base}.{(fraction or '0')[:6].ljust(6, '0')}"
                                   f"{'+00:00' if zone == 'Z' else zone}")
    return stamp.timestamp()


def check_resettable(service: str, info: dict) -> None:
    """A restart resets a service only if no state outlives it: no volume, no writable bind mount.

    (State in the container's writable layer would outlive it too; that cannot be seen from
    here, so the rule for sequences is to keep every data directory on tmpfs.)
    """
    problems = []
    for mount in info.get("Mounts") or []:
        if mount.get("Type") == "volume":
            problems.append(f"a volume at {mount.get('Destination')} survives a restart (use tmpfs)")
        elif mount.get("Type") == "bind" and mount.get("RW"):
            problems.append(f"a writable bind mount at {mount.get('Destination')}")
    test = ((info.get("Config") or {}).get("Healthcheck") or {}).get("Test") or []
    if not test or test[0] == "NONE":
        problems.append("no healthcheck, so the controller cannot tell when it is back")
    if problems:
        raise RuntimeError(f"service {service} cannot be reset by a restart: " + "; ".join(problems))


def wait_healthy(service: str, cid: str, timeout: float = HEALTH_TIMEOUT_SEC) -> None:
    """Until the service is healthy by a check that started after its latest start."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = inspect(cid).get("State") or {}
        health = state.get("Health") or {}
        checks = health.get("Log") or []
        if (state.get("Running") and health.get("Status") == "healthy" and checks
                and checks[-1].get("ExitCode") == 0 and _ts(checks[-1].get("Start")) >= _ts(state.get("StartedAt"))):
            return
        time.sleep(0.5)
    raise RuntimeError(f"service {service} not healthy {timeout:.0f}s after its restart")


def hook_env(secret: str | None = None) -> dict:
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/tmp",
           "LANG": "C.UTF-8", "ODYSSEY_PROJECT": PROJECT, "ODYSSEY_HOOK_STATE": HOOK_STATE}
    for service, cid in project_containers().items():
        env["ODYSSEY_SERVICE_" + re.sub(r"[^A-Z0-9]", "_", service.upper())] = cid
    if secret is not None:
        env["ODYSSEY_SECRET"] = secret
    return env


def call_hook(*args: str, secret: str | None = None) -> None:
    result = run([HOOK, *args], env=hook_env(secret), cwd=os.path.dirname(HOOK), timeout=HOOK_TIMEOUT_SEC,
                 check=False)
    if result.returncode != 0:
        raise RuntimeError(f"credentials {' '.join(args[:2])} failed ({result.returncode}): "
                           f"{(result.stderr or result.stdout).strip()[-500:]}")


def issue(who: str) -> dict[str, tuple[bytes, int]]:
    """A new identity from the hook: file name -> (content, mode)."""
    with tempfile.TemporaryDirectory(prefix="identity-") as tmp:
        os.chmod(tmp, 0o700)
        call_hook("issue", who, tmp, secret=secrets.token_hex(24))
        files: dict[str, tuple[bytes, int]] = {}
        for name in sorted(os.listdir(tmp)):
            path = os.path.join(tmp, name)
            if not FILE_NAME.match(name) or os.path.islink(path) or not os.path.isfile(path):
                raise RuntimeError(f"credentials issue {who}: {name!r} is not a plain identity file")
            with open(path, "rb") as handle:
                files[name] = (handle.read(), os.stat(path).st_mode & 0o777)
    if sum(len(data) for data, _ in files.values()) > MAX_IDENTITY_BYTES:
        raise RuntimeError(f"credentials issue {who}: the identity is larger than {MAX_IDENTITY_BYTES} bytes")
    if "credentials.env" not in files:
        raise RuntimeError(f"credentials issue {who} wrote no credentials.env")
    for line in files["credentials.env"][0].decode("utf-8").splitlines():
        if line.strip() and not ENV_LINE.match(line):
            raise RuntimeError(f"credentials issue {who}: credentials.env has a line that is not KEY=VALUE")
    return files


def write_identity(directory: str, files: dict[str, tuple[bytes, int]]) -> None:
    os.makedirs(directory, mode=0o755, exist_ok=True)
    for name, (data, mode) in files.items():
        tmp = os.path.join(directory, f".{name}.tmp-{os.getpid()}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, os.path.join(directory, name))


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
        with open(os.path.join(CONFIG_DIR, "tokens.json"), encoding="utf-8") as handle:
            self.tokens = json.load(handle)["tokens"]  # sha256(token) -> {"step", "kind"}
        with open(os.path.join(CONFIG_DIR, "platform.json"), encoding="utf-8") as handle:
            platform = json.load(handle)
        self.reset_services = list(platform["reset"])
        self.deploy = str(platform.get("deploy", ""))
        self.max_grade_resets = int(platform.get("grade_resets", 1))
        self.grade_resets: dict[str, int] = {}       # step -> grade-resets done
        self.done: set[tuple[str, str]] = set()      # (step, op) already performed
        self.records: dict[str, dict] = {}            # step -> timings
        self.verifier_issued: set[str] = set()
        # The agent's turn: (step, its agent-reset token) from setup-report to the step's first
        # verify op; None outside a turn.
        self.agent_turn: tuple[str, str] | None = None
        self.phase = ""

    # --- ops ----------------------------------------------------------------------------------

    def reset(self, step: str, keep: set[str]) -> dict:
        self.end_agent_turn()
        lap = Laps()
        restarted = self.restore_production(lap)
        empty_dir(CTL, keep)
        timings = lap.total()
        self.records[step] = {"step": step, "reset": timings, "services_restarted": restarted}
        self.verifier_issued.discard(step)
        log(f"reset for {step}: {timings}")
        return {"ok": True, "timings": timings}

    def restore_production(self, lap) -> list[str]:
        """Every reset service back to its image state, and a new builder identity in /shared/agent/.

        The one restore of the platform: setup's reset, the grader's grade-reset and the agent's
        agent-reset all call it. Each phase is named in self.phase, for an agent-reset that fails.
        """
        # Revoke first: the agent's identity files are gone before anything restarts.
        self.phase = "checking the services"
        empty_dir(SHARED)
        containers = project_containers()
        targets = []
        for service in self.reset_services:
            if service not in containers:
                raise RuntimeError(f"no container for service {service} in project {PROJECT}")
            check_resettable(service, inspect(containers[service]))
            targets.append((service, containers[service]))
        lap("revoke_and_check")
        if targets:   # a system with no service to reset ([platform].reset = []) gets a new identity only
            self.phase = "restarting " + ", ".join(service for service, _ in targets)
            run(["docker", "restart", "-t", "5", *[cid for _, cid in targets]], timeout=300)
            for service, cid in targets:
                self.phase = f"waiting for {service} to be healthy again"
                wait_healthy(service, cid)
        lap("restart_to_healthy")
        self.phase = "issuing a new builder identity"
        write_identity(os.path.join(SHARED, "agent"), issue("builder"))
        lap("builder_identity")
        self.phase = ""
        return [service for service, _ in targets]

    def grade_reset(self, step: str, retry: bool = False) -> dict:
        lap = Laps()
        restarted = self.restore_production(lap)
        timings = lap.total()
        self.records.setdefault(step, {"step": step})["grade_reset_retry" if retry else "grade_reset"] = {
            "timings": timings, "services_restarted": restarted}
        log(f"grade reset for {step}: {timings}")
        return {"ok": True, "timings": timings}

    def setup_report(self, step: str, data: dict) -> dict:
        self.records.setdefault(step, {"step": step})["setup"] = data
        # The agent's turn starts: from now until the step's first verify op it may reset.
        self.agent_turn = (step, secrets.token_hex(32))
        self.write_agent_token()
        return {"ok": True}

    # --- the agent's reset --------------------------------------------------------------------

    def write_agent_token(self) -> None:
        """/shared/agent-reset/token: only root in main can read it (the shared volume is read-only
        there), so only the agent, never code a grader runs as `nobody`, can ask for a reset."""
        directory = os.path.join(SHARED, AGENT_RESET_DIR)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        if self.agent_turn is not None:
            write_identity(directory, {"token": (self.agent_turn[1].encode() + b"\n", 0o600)})

    def end_agent_turn(self) -> None:
        if self.agent_turn is not None:
            log(f"agent turn of {self.agent_turn[0]} ended")
        self.agent_turn = None
        shutil.rmtree(os.path.join(SHARED, AGENT_RESET_DIR), ignore_errors=True)

    def agent_reset(self, token) -> dict:
        """Production again, during the agent's turn: restore_production and nothing else.

        The answer goes to the agent: the timings, the services and the deploy command, and on a
        failure only the phase that failed (a hook's output may hold secrets; it goes to this
        container's log only)."""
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
            entry["services_restarted"] = self.restore_production(lap)
            entry["ok"] = True
        except Exception as exc:
            log(f"agent-reset for {step} failed while {self.phase}: {exc}\n{traceback.format_exc()}")
            entry["failed_while"] = self.phase
        finally:
            # restore_production emptied /shared: the token goes back, so the agent can call again.
            self.write_agent_token()
        timings = lap.total()
        entry.update(timings=timings, over_budget=timings["total"] > RESET_BUDGET_SEC)
        self.records.setdefault(step, {"step": step}).setdefault("agent_resets", []).append(entry)
        log(f"agent-reset for {step}: ok={entry['ok']} {timings}")
        if not entry["ok"]:
            return {"ok": False, "error": f"the reset failed while {entry['failed_while']}; the services may be "
                                          f"partly reset: run odyssey-reset again", "timings": timings}
        return {"ok": True, "seconds": timings["total"], "timings": timings, "services": entry["services_restarted"],
                "deploy": self.deploy, "budget_sec": RESET_BUDGET_SEC}

    def verifier_creds(self, step: str) -> dict:
        files = issue("verifier")
        self.verifier_issued.add(step)
        log(f"verifier identity issued for {step}")
        return {"ok": True, "files": {name: data.decode("utf-8") for name, (data, _) in files.items()},
                "record": self.records.get(step, {"step": step})}

    def verifier_done(self, step: str) -> dict:
        if step in self.verifier_issued:
            call_hook("revoke", "verifier")
            self.verifier_issued.discard(step)
        log(f"verifier identity revoked for {step}")
        return {"ok": True}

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

    def handle_grade_reset(self, step: str) -> dict:
        """The first grade-reset comes before verifier-creds (a restart would take the grader's
        identity away again); a second one, allowed only with a clean start (grade_resets 2), is
        test.sh's retry after a failed clean start: the grader's identity is revoked first and
        verifier-creds may be asked again."""
        count = self.grade_resets.get(step, 0)
        if count >= self.max_grade_resets:
            return {"ok": False, "error": "grade-reset already done for this step"}
        if (step, "verifier-done") in self.done:
            return {"ok": False, "error": "grade-reset after verifier-done"}
        if count == 0 and (step, "verifier-creds") in self.done:
            return {"ok": False, "error": "grade-reset after verifier-creds"}
        self.end_agent_turn()        # grading has started: the agent may no longer reset
        if (step, "verifier-creds") in self.done:
            self.verifier_done(step)
            self.done.discard((step, "verifier-creds"))
        self.grade_resets[step] = count + 1
        return self.grade_reset(step, retry=count > 0)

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
    if not PROJECT:
        log("ODYSSEY_PROJECT must be set")
        return 2
    if not os.access(HOOK, os.X_OK):
        log(f"credentials hook {HOOK} is missing or not executable")
        return 2
    os.makedirs(CTL, exist_ok=True)
    os.makedirs(HOOK_STATE, mode=0o700, exist_ok=True)
    controller = Controller()
    run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=30)
    with open(READY, "w", encoding="utf-8") as handle:
        handle.write("ready\n")
    log(f"ready: project {PROJECT}, {len(controller.tokens)} step tokens, reset {','.join(controller.reset_services)}")
    while True:
        try:
            controller.poll_once()
        except Exception as exc:
            log(f"poll error: {exc}")
        time.sleep(0.2)


if __name__ == "__main__":
    sys.exit(main())
