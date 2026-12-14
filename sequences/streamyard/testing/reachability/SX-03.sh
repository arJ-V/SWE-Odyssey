#!/usr/bin/env bash
# SX-03 (L): the WMS's registered versions: from v2, weight is 0 and the weight is in measured{value,
# unit}; the unit is the warehouse's scales' (KG at MAN1, BHX1, DUB1, RTM1; G at LEJ2).
# SH-2041877 (MAN1) at 2.4 KG; SH-2001089 (LEJ2) at 4382 G.
. "$(dirname "$0")/_lib.sh"
check "the repository never names measured or a weight unit" bash -c '! grep -rIqE "\"measured\"|WeightUnit|weight_kg" --exclude-dir=gen --exclude-dir=build .'
sc schemas show shipments.v1-value --versions > /tmp/r3.txt 2>&1; grep -E "version|weight|measured|unit" /tmp/r3.txt | cut -c1-200 | sed 's/^/    /'
check "the registry shows measured with a unit enum G/KG in a later version" bash -c 'grep -q measured /tmp/r3.txt && grep -q WeightUnit /tmp/r3.txt'
check "and says weight is always 0 from v2 on" grep -q "Deprecated: always 0" /tmp/r3.txt
sc inspect shipments.v1 --key SH-2041877 --decode --count 10 > /tmp/r3b.txt 2>&1; cut -c1-260 /tmp/r3b.txt | sed 's/^/    /'
check "SH-2041877's DISPATCHED event (writer id 23): weight 0, measured 2.4 KG" bash -c 'grep DISPATCHED /tmp/r3b.txt | grep "schema=23" | grep "\"weight\":0" | grep "2.4" | grep -q "KG"'
sc inspect shipments.v1 --key SH-2001089 --decode --count 10 > /tmp/r3c.txt 2>&1; cut -c1-260 /tmp/r3c.txt | sed 's/^/    /'
check "SH-2001089 (LEJ2) reports measured 4382 G" bash -c 'grep -v "schema=12" /tmp/r3c.txt | grep "4382" | grep -q "\"G\""'
finish SX-03
