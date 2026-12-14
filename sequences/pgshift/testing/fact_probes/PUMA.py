"""PUMA: the pinned Puma under PS-05's 250-client load (pin check; PS-05's "none over 10 s").

4 single-mode Puma processes x 8 threads on crateline_tx, 250 clients on keep-alive connections.
Measured: the load's own failures and requests over 10 s, and the latency of requests on new TCP
connections during it (a driver that reconnects, or one whose connection Puma closed). Puma 7.2.3
(the newest 7.x at least two weeks old, now the image's pin) against 6.6.1 (the design's pin), each
from its own lockfile (the main image's Gemfile with only Puma changed).
"""

import os
import shutil
import time

from _common import Verdict, sh
from _rails import Load, Puma, app_copy, rails_env, request

v = Verdict("PUMA")
gem6 = "/tmp/gems_puma6"
if not os.path.exists(f"{gem6}/Gemfile.lock"):
    os.makedirs(gem6, exist_ok=True)
    gf = "\n".join('gem "puma", "6.6.1"' if ln.startswith('gem "puma"') else ln for ln in open("/app/Gemfile").read().splitlines())
    open(f"{gem6}/Gemfile", "w").write(gf + "\n")
    shutil.copy("/app/Gemfile.lock", f"{gem6}/Gemfile.lock")
    shutil.copy("/app/.ruby-version", f"{gem6}/.ruby-version")
    r = sh(f"cd {gem6} && BUNDLE_GEMFILE={gem6}/Gemfile bundle lock --update puma && BUNDLE_GEMFILE={gem6}/Gemfile bundle install",
           timeout=900)
    v.check(r.returncode == 0, f"Puma 6.6.1 bundle ({r.stdout.strip().splitlines()[-1:] or r.stderr[-200:]})")

for label, gemfile in (("puma 6.6.1", f"{gem6}/Gemfile"), ("puma 7.2.3", "/app/Gemfile")):
    app = app_copy()
    env = rails_env("tx", ACTOR_MODE="tx", BUNDLE_GEMFILE=gemfile)
    puma = Puma(app, env, n=4, threads=8)
    version = sh(f"cd {app} && BUNDLE_GEMFILE={gemfile} bundle exec puma --version").stdout.strip()
    for port in puma.ports:
        request(port, "GET", "/orders/1", "tok_1")
    load = Load(puma.ports, clients=250)
    time.sleep(5)
    lat = []
    for i in range(8):
        t0 = time.monotonic()
        try:
            request(puma.ports[i % 4], "GET", "/orders/1", "tok_1", fresh=True, timeout=30)
            lat.append(round(time.monotonic() - t0, 2))
        except TimeoutError:
            lat.append(">30")
        time.sleep(1)
    time.sleep(10)
    res = load.stop()
    puma.stop()
    rate = res["requests"] / 23
    v.note(f"{label} ({version}): load {res} (~{rate:.0f} req/s); GETs on new connections during it: {lat}")
    slow_new = [x for x in lat if x == ">30" or x > 10]
    if label.startswith("puma 6"):
        if slow_new:
            v.narrower(f"Puma 6.6.1: {len(slow_new)}/8 requests on new connections waited over 10 s under 250 keep-alive clients")
    else:
        v.check(not slow_new and res["over_10s"] == 0, f"{label}: no request over 10 s, new connections included")
v.done()
