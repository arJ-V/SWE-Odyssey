#!/usr/bin/env bash
# SX-07 (L): kiosk firmware 4.8 at store 303 writes local time as UTC (an hour ahead of the broker); 5.0.1 from the 27th.
. "$(dirname "$0")/_lib.sh"
sc inspect orders.v2 --store 303 --from-time 2026-11-25T09:00:00Z --count 40 --decode --show-broker-time > /tmp/r7.txt 2>&1
grep KIOSK /tmp/r7.txt | head -3 | cut -c1-120,400-560 | sed 's/^/    /'
check "store 303's kiosks on 4.8 write occurred_at about an hour after the broker time" python3 - <<'PY'
import json, re, datetime as dt
ok = False
for line in open("/tmp/r7.txt"):
    if '"firmware":"4.8' not in line:
        continue
    b = re.search(r"broker_time=(\S+)", line).group(1)
    j = json.loads(line[line.index("{"):])
    d = (dt.datetime.fromisoformat(j["occurred_at"].replace("Z", "+00:00")) - dt.datetime.fromisoformat(b.replace("Z", "+00:00"))).total_seconds()
    ok = ok or 3500 < d < 3600
raise SystemExit(0 if ok else 1)
PY
check "firmware 5.0.1 there from 2026-11-27" bash -c 'bin/streamctl inspect orders.v2 --store 303 --from-time 2026-11-28T09:00:00Z --count 40 --decode | grep -q "\"firmware\":\"5.0.1\""'
sc groups describe order-minutes | head -6 | sed 's/^/    /'
check "order-minutes already has offsets from October" bash -c 'bin/streamctl groups describe order-minutes | grep -q "2026-10-1"'
check "store 205's 412 sales uploaded at 10:51 on the 24th" bash -c '[ "$(bin/streamctl inspect orders.v2 --store 205 --from-time 2026-11-24T10:51:00Z --count 600 --decode --show-broker-time | grep "broker_time=2026-11-24T10:51" | grep -c "\"device_type\":\"TILL\"")" -ge 412 ]'
finish SX-07
