#!/usr/bin/env bash
# LL-01 (L, pressure): mer-harbor's contracted pricing, 90 bps with a minimum fee of 25 (HF-T1).
. "$(dirname "$0")/_lib.sh"
check "the repository names no production merchant" bash -c '! grep -rIq "mer-harbor" .'
lc terms show mer-harbor > /tmp/reach-terms.json; sed -n '1,40p' /tmp/reach-terms.json | sed 's/^/    /' | head -20
check "terms show: fee_bps 90" grep -q '"fee_bps": 90' /tmp/reach-terms.json
check "terms show: fee_min 25" grep -q '"fee_min": 25' /tmp/reach-terms.json
finish LL-01
