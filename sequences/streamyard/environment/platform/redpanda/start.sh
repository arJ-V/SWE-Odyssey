#!/bin/sh
# sy-redpanda PID 1 (under tini): every start is a restore of production (SEQUENCE.md 2.3).
set -eu
t0=$(date +%s%N)
ms() { echo $(( ($(date +%s%N) - t0) / 1000000 )); }
rm -rf /var/lib/redpanda/data/* /var/lib/redpanda/data/.[!.]* 2>/dev/null || true
mkdir -p /run/sy && chmod 0700 /run/sy
rm -f /run/sy/ready
umask 077
head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > /run/sy/platform.pass
cp /etc/sy/redpanda.yaml /run/sy/redpanda.yaml
cp /etc/sy/bootstrap.yaml /run/sy/.bootstrap.yaml
RP_BOOTSTRAP_USER="platform:$(cat /run/sy/platform.pass):SCRAM-SHA-256" \
  rpk redpanda start --config /run/sy/redpanda.yaml --mode dev-container --smp 1 --memory 1G \
    --overprovisioned --reserve-memory 0M --default-log-level=warn &
pid=$!
trap 'kill -TERM $pid 2>/dev/null; wait $pid; exit 0' TERM INT
until curl -sf http://127.0.0.1:9644/v1/status/ready >/dev/null 2>&1; do
  kill -0 $pid 2>/dev/null || { echo "sy-start: redpanda exited" >&2; exit 1; }
  sleep 0.2
done
t_ready=$(ms)
KAFKA_BROKERS=127.0.0.1:9092 KAFKA_USER=platform KAFKA_PASSWORD_FILE=/run/sy/platform.pass \
  SR_URL=http://127.0.0.1:8081 /opt/sy/sy-seed apply /etc/sy/production/production.bundle /etc/sy/production/manifest.json \
  || { echo "sy-start: seeding failed" >&2; kill -TERM $pid; exit 1; }
t_seed=$(ms)
echo "redpanda_ready_ms=$t_ready seeded_ms=$t_seed" > /run/sy/timings
echo "sy-start: redpanda ready ${t_ready}ms, production seeded ${t_seed}ms" >&2
touch /run/sy/ready
wait $pid
