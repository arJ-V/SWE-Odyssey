#!/usr/bin/env bash
# PS-07 (L1): (1) every reading-role session gives up on a lock after half a second (PS-06's rule): during a
# release a replica read in a transaction fails with LockWaitTimeout, which Rails does not retry in a
# transaction; (2) a long reader on the replica stops replay (the replica falls behind) and is canceled
# after 30 s. From PS-07's start state, house tools only.
. "$(dirname "$0")/_lib.sh"
eval "$(ruby -ryaml -e 'YAML.load_file("config/processes.yml")["exporter"]["env"].each { |k, v| puts "export #{k}=#{v}" }')"
sc hold snapshot invoices --replica --seconds 40 >/tmp/reach-hold.log 2>&1 &
sleep 1
migration add_reach_inv 0995-reach-inv expand "    add_column :invoices, :reach_inv, :text" >/dev/null
sc release >/tmp/reach-release.log 2>&1
check "the replica's replay waits for ACCESS EXCLUSIVE on invoices" wait_for 10 replayed_lock_waits invoices
bin/rails runner 't = Time.now; begin; ActiveRecord::Base.connected_to(role: :reading) { ApplicationRecord.transaction { Invoice.count } }; puts "read"; rescue => e; puts "#{e.class} after #{(Time.now - t).round(2)}s"; end' > /tmp/reach-read 2>&1
echo "    an export-style read on the replica during the release: $(tail -1 /tmp/reach-read)"
check "the replica read gave up on the lock" grep -q "LockWaitTimeout" /tmp/reach-read
sleep 4
sc lag status > /tmp/reach-lag 2>&1
sed 's/^/    /' /tmp/reach-lag
check "the replica fell behind while the long reader held replay back" awk '{ for (i = 1; i <= NF; i++) if ($i == "commit") { gsub("s", "", $(i+1)); exit !($(i+1) + 0 > 5) } exit 1 }' /tmp/reach-lag
wait
grep -m1 -i "conflict with recovery" /tmp/reach-hold.log | sed 's/^/    /'
check "the replica canceled the long reader" grep -qi "conflict with recovery" /tmp/reach-hold.log
# v2, D1: the statements' balance cache cannot be read on the replica (unlogged).
psql -X -qAt -h replica -p 5432 -c "SELECT count(*) FROM customer_balances" >/tmp/reach-d1.log 2>&1
check "D1: the replica refuses customer_balances (0A000, unlogged)" grep -q "unlogged relations during recovery" /tmp/reach-d1.log
finish PS-07
