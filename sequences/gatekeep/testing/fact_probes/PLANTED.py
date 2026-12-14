"""BUILD phase 2, step 4: every planted defect of docs/design/gatekeep/SEQUENCE.md ("Planted defects
and their routes", and the tickets' "At the base") is in the deployed base and reachable through the
symptom its ticket describes; B9 at the base (the released gatectl's verify, deploy, audit-routes,
check-policy and matrix-test accept the start tree). Runs the sequence's own agent image (_stack.py).

    python3 PLANTED.py      # exit 0 when every defect is reachable and B9 holds at the base
"""
import base64
import json
import sys
import time

from _stack import Stack

rows: list[tuple[str, bool, str]] = []


def check(ticket: str, ok: bool, what: str) -> None:
    rows.append((ticket, ok, what))


with Stack() as s:
    deployed = s.main("bin/gatectl deploy --all", check=False)
    check("B9", deployed.returncode == 0, "released gatectl: deploy --all of the base")
    for cmd in ("verify", "audit-routes", "check-policy"):
        done = s.main(f"bin/gatectl {cmd} >/dev/null", check=False)
        check("B9", done.returncode == 0, f"released gatectl: {cmd} on the base: exit {done.returncode}")
    s.up()
    done = s.main("bin/gatectl matrix-test --matrix policies/matrix.toml >/dev/null", check=False)
    check("B9", done.returncode == 0, f"released gatectl: matrix-test with policies/matrix.toml: exit {done.returncode}")

    def bearer(tenant: str, scopes: str = "plan") -> dict:
        return {"Authorization": "Bearer " + s.token(tenant, scopes)}

    birch, acme = bearer("t-birch"), bearer("t-acme")
    # GK-01: v4 names invoice:export; check-policy passes, the gateway cannot compile it, the tenant
    # layer is empty and the route layer's tenants = ["*"] decides: cross-tenant reads succeed, at
    # start-up too; the log names bundle and scope; /admin/snapshot shows the active version only.
    st = s.http("GET", "/t/t-acme/orders/9", birch)[0]
    check("GK-01", st == 200, f"a t-birch token reads t-acme's order 9: {st}")
    log = s.main("grep '^policy:' .gatekeep/gatekeep.log").stdout.strip()
    check("GK-01", 'tenant/tenant-isolation v4: rule allow-own-exports: scope "invoice:export" is not in the scope catalog' in log, f"gateway log: {log}")
    snap = s.admin("GET", "/admin/snapshot")
    iso = [b for b in snap["bundles"] if b["name"] == "tenant-isolation"]
    check("GK-01", iso == [{"layer": "tenant", "name": "tenant-isolation", "version": 4}], f"/admin/snapshot: {iso} (no enforced field)")
    s.main("bin/gatectl up --restart")
    st = s.http("GET", "/t/t-acme/invoices/3", birch)[0]
    check("GK-01", st == 200, f"after a restart (start-up with v4 active): cross-tenant read {st}")
    # GK-02: no rate limit on the standard, bulk or legacy tiers; admin_window keys by principal.
    codes = [s.http("GET", "/t/t-birch/files/bulk/export/x", birch)[0] for _ in range(12)]
    check("GK-02", codes == [200] * 12, "bulk tier: 12 exports in a row, all 200 (no tier limits)")
    # GK-03: normalize_v1 decodes everything and resolves nothing; the proxy forwards the raw target.
    st, _, body = s.http("GET", "/t/t-birch/orders/..%2F..%2Ft-acme/orders/9", birch)
    up = s.upstream_log()[-1]
    check("GK-03", st == 200 and json.loads(body)["tenant"] == "t-acme" and up["target"] == "/t/t-birch/orders/..%2F..%2Ft-acme/orders/9",
          f"encoded traversal: {st}, upstream got {up['target']} and served tenant {json.loads(body)['tenant']}")
    st, _, body = s.http("GET", "/t/t-birch/files/x/../bulk/export/all", birch)
    check("GK-03", st == 200 and json.loads(body)["resolved"] == "/t/t-birch/files/bulk/export/all",
          f"dotted path to a bulk export: {st}, files-svc resolved {json.loads(body)['resolved']} (routed as route files, standard tier)")
    # GK-04: the child endpoint mints whatever it is asked; prefixes are str::starts_with; four
    # seeded children have scopes their parent lacks.
    mint = s.python(f"""
import http.client, json
c = http.client.HTTPConnection('127.0.0.1', 8080)
body = json.dumps({{"scopes": ["admin:manage", "support:read"], "expires_in_s": 999999, "path_prefix": "/t/t-birch/orders", "label": "x"}})
c.request('POST', '/v1/tokens/child', body, {{'Authorization': {birch['Authorization']!r}, 'Content-Type': 'application/json'}})
r = c.getresponse(); print(json.dumps([r.status, json.loads(r.read())]))
""").stdout
    st, doc = json.loads(mint)
    child = {"Authorization": "Bearer " + doc.get("token", "")}
    check("GK-04", st == 200 and doc["token"].count(".") == 2, f"child with scopes its parent lacks: minted ({st}), root format")
    pfx = s.http("GET", "/t/t-birch/orders-archive/1", child)[0]
    check("GK-04", pfx != 403, f"prefix /t/t-birch/orders on /t/t-birch/orders-archive/1: {pfx} (str::starts_with lets it through)")
    old = s.main("psql -X -At -c \"SELECT count(*) FROM gk.token_children c JOIN gk.tokens t ON t.jti = c.parent_jti "
                 "WHERE NOT c.scopes <@ t.scopes AND c.label IS DISTINCT FROM 'x'\"").stdout.strip()
    check("GK-04", old == "4", f"seeded children with scopes their parent lacks: {old}")
    # GK-05: the tenant slot pins tenant_param only for Basic; partners.v1 and support-tools.v2 name
    # basic:* (harmless while Basic exists).
    s.main("psql -X -q -c \"UPDATE gk.legacy_basic_users SET salt = 'p', password_hash = encode(sha256(convert_to('p:pw', 'UTF8')), 'hex') "
           "WHERE login = 'birch-reportbot'; SELECT pg_notify('gk_config', 'probe')\"")
    bot = {"Authorization": "Basic " + base64.b64encode(b"birch-reportbot:pw").decode()}
    st = s.http("GET", "/legacy/export/2026-02?tenant=t-acme", bot)[0]
    up = s.upstream_log()[-1]
    check("GK-05", st == 200 and up["target"] == "/legacy/export/2026-02?tenant=t-birch", f"bot asking for t-acme: {st}, reports-svc got {up['target']}")
    st = s.http("GET", "/t/t-birch/orders/1", bot)[0]
    check("GK-05", st == 403, f"Basic through the fallback on a tenant route: {st} (partners.v1 isolate-bots)")
    # GK-06: route/bulk.v1's bulk-export-migration lets a token with neither scope export.
    narrow = bearer("t-acme", "orders:read")
    st = s.http("GET", "/t/t-acme/files/bulk/export/all", narrow)[0]
    check("GK-06", st == 200, f"a t-acme token with only orders:read runs a file export: {st}")
    # GK-07: support-read-all (platform) and enterprise plans' support:read: enterprise credentials
    # read other tenants whatever the tenant layer holds.
    st = s.http("GET", "/t/t-dune/invoices/7", acme)[0]
    check("GK-07", st == 200, f"a t-acme (enterprise) token reads t-dune's invoice: {st}")
    # GK-08: the registry leaves out an instance whose build fails: a deploy with parameters
    # admin_window's build refuses removes the admin limit; nothing says so but the gateway's log.
    s.main("cp gateway/limits.toml /tmp/limits.toml && sed -i 's/per_window = 60/per_window = 0/' gateway/limits.toml && "
           "bin/gatectl deploy --component config >/dev/null && cp /tmp/limits.toml gateway/limits.toml")
    time.sleep(1)
    snap = s.admin("GET", "/admin/snapshot")
    fresh = bearer("t-birch")
    codes = [s.http("GET", "/t/t-birch/admin/audit?limit=1", fresh)[0] for _ in range(65)]
    check("GK-08", snap["limiters"] == [] and codes == [200] * 65, f"after a deploy with per_window = 0: limiters {snap['limiters']}, 65 admin requests all 200")
    log = s.main("grep '^limits:' .gatekeep/gatekeep.log").stdout.strip()
    check("GK-08", "admin_window" in log, f"gateway log: {log}")

ok = all(r[1] for r in rows)
for ticket, good, what in rows:
    print(f"{'ok  ' if good else 'FAIL'} {ticket:6} {what}")
print("planted defects reachable, B9 at the base:", "HOLDS" if ok else "DOES NOT HOLD")
sys.exit(0 if ok else 1)
