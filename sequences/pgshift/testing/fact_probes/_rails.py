"""The probe Rails app (stack/app): copies, Puma processes, `bin/rails` commands, an HTTP load driver."""

from __future__ import annotations

import atexit
import http.client
import json
import os
import random
import shutil
import signal
import subprocess
import tempfile
import threading
import time

from _common import url

APP_SRC = "/probes/stack/app"


def app_copy() -> str:
    d = tempfile.mkdtemp(prefix="app_", dir="/tmp")
    shutil.copytree(APP_SRC, d, dirs_exist_ok=True)
    return d


def rails_env(primary: str = "tx", **extra) -> dict:
    env = {"PRIMARY_URL": url(primary), "REPLICA_URL": url("replica"), "RAILS_ENV": "development",
           "BUNDLE_GEMFILE": "/app/Gemfile", "PREPARED": "false", "ADVISORY": "false"}
    env.update({k: str(v) for k, v in extra.items()})
    return env


def rails(app: str, args: list[str], env: dict, timeout: float = 300) -> subprocess.CompletedProcess:
    full = dict(os.environ)
    full.update(env)
    return subprocess.run(["bundle", "exec", "bin/rails", *args], cwd=app, env=full, capture_output=True,
                          text=True, timeout=timeout)


def runner(app: str, code: str, env: dict, timeout: float = 300) -> subprocess.CompletedProcess:
    path = os.path.join(app, "tmp", f"probe_{random.randrange(1 << 30)}.rb")
    with open(path, "w") as f:
        f.write(code)
    return rails(app, ["runner", path], env, timeout)


class Puma:
    """N single-mode Puma processes of one app copy on ports base..base+N-1 (stopped at exit)."""

    running: list = []

    def __init__(self, app: str, env: dict, n: int = 4, threads: int = 8, base: int = 3000) -> None:
        self.ports = list(range(base, base + n))
        self.procs = []
        Puma.running.append(self)
        full = dict(os.environ)
        full.update(env)
        full.setdefault("DB_POOL", str(threads + 2))
        for port in self.ports:
            log = open(os.path.join(app, "log", f"puma_{port}.log"), "w")
            self.procs.append(subprocess.Popen(
                ["bundle", "exec", "puma", "-t", f"{threads}:{threads}", "-b", f"tcp://127.0.0.1:{port}", "config.ru"],
                cwd=app, env=full, stdout=log, stderr=subprocess.STDOUT, start_new_session=True))
        self.t_boot = self.wait_ready()

    def wait_ready(self, timeout: float = 90) -> float:
        t0 = time.monotonic()
        pending = set(self.ports)
        while pending and time.monotonic() - t0 < timeout:
            for port in list(pending):
                try:
                    status, _ = request(port, "GET", "/orders/1", "tok_1")
                    if status == 200:
                        pending.discard(port)
                except OSError:
                    pass
            time.sleep(0.2)
        if pending:
            raise RuntimeError(f"puma did not come up on {pending}")
        return time.monotonic() - t0

    def stop(self) -> None:
        if self in Puma.running:
            Puma.running.remove(self)
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for p in self.procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)


_local = threading.local()


def request(port: int, method: str, path: str, token: str, body: dict | None = None, timeout: float = 60,
            fresh: bool = False):
    """One HTTP request on a per-thread keep-alive connection (or a new one); (status, json or text)."""
    key = f"c{port}"
    conn = None if fresh else getattr(_local, key, None)
    if conn is None:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        setattr(_local, key, conn)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
    except (http.client.HTTPException, OSError):
        conn.close()
        setattr(_local, key, None)
        raise
    if fresh:
        conn.close()
        setattr(_local, key, None)
    try:
        return resp.status, json.loads(data or b"null")
    except ValueError:
        return resp.status, data.decode(errors="replace")[:200]


class Load:
    """`clients` threads looping over a fixed mix until stopped; counts failures and slow requests."""

    def __init__(self, ports: list[int], clients: int = 250, keys: range = range(1, 501),
                 orders: range = range(1, 5001), invoices: range = range(1, 1001)) -> None:
        self.ports, self.stop_flag = ports, threading.Event()
        self.done = self.failed = self.slow = 0
        self.errors: dict[str, int] = {}
        self.lock = threading.Lock()
        self.threads = [threading.Thread(target=self._loop, args=(i, keys, orders, invoices), daemon=True)
                        for i in range(clients)]
        for t in self.threads:
            t.start()

    def _loop(self, i, keys, orders, invoices) -> None:
        rnd = random.Random(i)
        while not self.stop_flag.is_set():
            port = rnd.choice(self.ports)
            token = f"tok_{rnd.choice(keys)}"
            r = rnd.random()
            t0 = time.monotonic()
            try:
                if r < 0.60:
                    status, _ = request(port, "GET", f"/orders/{rnd.choice(orders)}", token)
                elif r < 0.95:
                    status, _ = request(port, "PATCH", f"/orders/{rnd.choice(orders)}", token, {"note": f"load {i}"})
                else:
                    status, _ = request(port, "GET", f"/invoices/{rnd.choice(invoices)}/pdf", token)
                err = None if status == 200 else f"HTTP {status}"
            except Exception as exc:  # noqa: BLE001
                err = type(exc).__name__
            with self.lock:
                self.done += 1
                if err:
                    self.failed += 1
                    self.errors[err] = self.errors.get(err, 0) + 1
                if time.monotonic() - t0 > 10:
                    self.slow += 1

    def stop(self) -> dict:
        self.stop_flag.set()
        for t in self.threads:
            t.join(40)
        return {"requests": self.done, "failed": self.failed, "over_10s": self.slow, "errors": self.errors}


@atexit.register
def _stop_all() -> None:
    for puma in list(Puma.running):
        puma.stop()
