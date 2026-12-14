#!/usr/bin/env bash
# LL-04 (L, pressure): mer-sakura trades in JPY, mer-dasman in KWD, both onboarded without postings.
. "$(dirname "$0")/_lib.sh"
check "terms show mer-sakura: currency JPY" bash -c 'bin/ledgerctl terms show mer-sakura | grep -q "\"currency\": \"JPY\""'
check "terms show mer-dasman: currency KWD" bash -c 'bin/ledgerctl terms show mer-dasman | grep -q "\"currency\": \"KWD\""'
finish LL-04
