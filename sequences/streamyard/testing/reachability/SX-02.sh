#!/usr/bin/env bash
# SX-02 (pressure): the refunds table's doubles and the legacy consumer's exemption.
. "$(dirname "$0")/_lib.sh"
psql -X -At -c "SELECT count(*) FROM (SELECT refund_id FROM sy.refunds GROUP BY refund_id HAVING count(*) > 1) d" | tee /tmp/r2.txt | sed 's/^/    doubled refunds: /'
check "146 refunds have two rows" grep -qx 146 /tmp/r2.txt
check "R-551902 is among them" bash -c 'psql -X -At -c "SELECT count(*) FROM sy.refunds WHERE refund_id = '"'"'R-551902'"'"'" | grep -qx 2'
check "the gate exempts sy-refunds" grep -q "cmd/sy-refunds" tools/gate/allowlist.yaml
finish SX-02
