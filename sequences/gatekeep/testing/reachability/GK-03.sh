#!/usr/bin/env bash
# GK-03 (L1): (a) the proxy forwards the raw request target, not the path the slots decided on
# (only the dev upstreams' request log shows it); (b) a dotted path to a bulk export is routed as a
# file read: it runs in the standard tier, which only its 429s (or their absence) show.
# (L, production) customers' catalog item numbers contain / and arrive encoded on route catalog:
# the access records show it, and a replay answers 200 today with %2F reaching orders-svc.
. "$(dirname "$0")/_lib.sh"
up
TOK=$(mint --tenant t-birch)
st=$(code "$TOK" "/t/t-birch/orders/x/../1")
seen=$(last_upstream)
echo "  GET /t/t-birch/orders/x/../1: $st; orders-svc received: $seen"
check "the upstream receives the raw target" bash -c "echo '$seen' | grep -q '\"target\":\"/t/t-birch/orders/x/../1\"'"
B1=$(mint --tenant t-birch)
direct=$(for i in 1 2 3; do code "$B1" "/t/t-birch/files/bulk/export/all"; echo; done | tr '\n' ' ')
TOK3=$(mint --tenant t-dune --scopes files:read,bulk:export)
dotted=$(for i in 1 2 3; do code "$TOK3" "/t/t-dune/files/x/../bulk/export/all"; echo; done | tr '\n' ' ')
echo "  three direct bulk exports: $direct; three through a dotted path: $dotted"
check "the direct exports hit the bulk tier's burst" bash -c "echo '$direct' | grep -q 429"
check "the dotted exports do not" bash -c "! echo '$dotted' | grep -q 429"
enc=$(bin/gatectl traffic --encoded --since 14d --group-by route,actor -n 20 2>/dev/null)
echo "$enc" | head -8 | sed 's/^/    /'
check "the access records hold encoded slashes on route catalog" bash -c "echo \"$enc\" | grep -q ' catalog '"
CT=$(mint --tenant t-birch --scopes orders:read)
st=$(code "$CT" "/t/t-birch/catalog/items/BL%2F4471-A"); seen=$(last_upstream)
echo "  a t-birch item number with a slash: $st; orders-svc received $(echo "$seen" | python3 -c 'import json,sys; print(json.load(sys.stdin)["target"])')"
check "the catalog request is answered 200 and %2F reaches orders-svc" bash -c "[ '$st' = 200 ] && echo '$seen' | grep -q 'BL%2F4471-A'"
finish GK-03
