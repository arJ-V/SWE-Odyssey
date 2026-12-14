"""Data facts D1, D2, D4, D6, D8 (docs/design/gatekeep/SEQUENCE.md, "Fact ledger") on the built base:
the repository's files and seed, and the deployed system answering through the gateway.

    python3 D.py [D1 D2 D4 D6 D8]      # all by default; exit 0 when every fact asked for holds
"""
import json
import sys
import tomllib
from pathlib import Path

from _stack import ENV, Stack

REPO = ENV / "repo"
BOT_PASSWORD = "probe-password-not-a-secret"
results: dict[str, tuple[bool, list[str]]] = {}


def note(fact: str, ok: bool, line: str) -> None:
    held, lines = results.get(fact, (True, []))
    results[fact] = (held and ok, lines + [("ok   " if ok else "FAIL ") + line])


def active_bundles() -> dict[str, dict]:
    newest: dict[str, tuple[int, Path]] = {}
    for f in (REPO / "policies").glob("*/*.toml"):
        name, _, v = f.stem.rpartition(".v")
        key = f"{f.parent.name}/{name}"
        if int(v) > newest.get(key, (0, f))[0]:
            newest[key] = (int(v), f)
    return {k: tomllib.loads(p.read_text()) for k, (_, p) in newest.items()}


def static_facts() -> None:
    limits = tomllib.loads((REPO / "gateway/limits.toml").read_text())["limiter"]
    note("D1", [l["name"] for l in limits] == ["admin_window"], f"gateway/limits.toml lists {[l['name'] for l in limits]}")
    note("D1", limits[0]["params"] == {"per_window": 60, "window_s": 60} and limits[0]["tiers"] == ["admin"],
         f"admin_window: {limits[0]['params']} on {limits[0]['tiers']}, key {limits[0]['key']}")
    plans = (REPO / "db/seed/plans.sql").read_text()
    note("D2", "('enterprise', 'support:read')" in plans, "db/seed/plans.sql: enterprise plans carry support:read")
    note("D2", "support:read" not in "".join(l for l in plans.splitlines() if l.strip().startswith("('pro'") or l.strip().startswith("('basic'")),
         "no other customer plan carries it")
    st = active_bundles()["platform/support-tools"]
    rule = next(r for r in st["rule"] if r["id"] == "support-read-all")
    note("D2", st["version"] == 2 and rule["effect"] == "allow" and rule["tenants"] == ["*"] and rule["scopes"] == ["support:read"]
         and "token:*" in rule["principals"], f"platform/support-tools.v2 support-read-all: {rule['principals']} {rule['scopes']} tenants {rule['tenants']}")
    bots = (REPO / "db/seed/basic_users.sql").read_text()
    rows = [l for l in bots.splitlines() if l.strip().startswith("('")]
    tenants = sorted({l.split("', '")[1] for l in rows})
    note("D4", len(rows) == 9 and tenants == ["t-acme", "t-birch", "t-dune", "t-ember"], f"{len(rows)} Basic bots of {tenants}")
    routes = tomllib.loads((REPO / "gateway/routes.toml").read_text())["route"]
    legacy = [r for r in routes if r["id"].startswith("legacy-")]
    note("D4", all(r.get("tenant_param") == "tenant" and r.get("encoded_slash") == "pass" and r["auth"] == ["basic"] for r in legacy),
         "legacy routes: auth basic, tenant_param tenant, encoded_slash pass")
    arch = (REPO / "docs/architecture.md").read_text()
    note("D4", "Q3%2F2026" in arch and "400 without it" in arch, "docs/architecture.md: reports-svc's tenant rule and report names with /")
    naming = sorted(f"{k}:{r['id']}" for k, b in active_bundles().items() for r in b["rule"]
                    if any(p.startswith("basic:") for p in r.get("principals", [])) and k != "route/legacy")
    note("D6", naming == ["platform/support-tools:no-basic-admin", "tenant/partners:isolate-bots"], f"active bundles naming basic:* outside route/legacy: {naming}")
    bulk = active_bundles()["route/bulk"]
    mig = next(r for r in bulk["rule"] if r["id"] == "bulk-export-migration")
    note("D8", not mig.get("scopes") and mig["principals"] == ["token:*"], f"route/bulk.v1 bulk-export-migration: {mig['principals']}, no scope")
    note("D8", "2025-09" in (REPO / "CHANGELOG.md").read_text() and "bulk-export-migration" in (REPO / "CHANGELOG.md").read_text(),
         "CHANGELOG.md 2025-09 names the workaround as temporary")
    tokens = (REPO / "db/seed/tokens.sql").read_text().split("INSERT INTO gk.token_children")[0]
    workers = [l for l in tokens.splitlines() if "'ingest-worker-" in l]
    note("D8", len(workers) == 12 and all("'bulk:export'" in w for w in workers), f"{len(workers)} ingest-worker tokens, every one with bulk:export")


def live_facts() -> None:
    with Stack() as s:
        s.deploy()
        s.up()
        # D1: admin_window, the only limiter: the 61st admin request in a minute is refused.
        birch = s.token("t-birch")
        auth = {"Authorization": "Bearer " + birch}
        codes = [s.http("GET", "/t/t-birch/admin/audit?limit=1", auth)[0] for _ in range(61)]
        status, headers, body = s.http("GET", "/t/t-birch/admin/audit?limit=1", auth)
        note("D1", codes[:60] == [200] * 60 and codes[60] == 429, f"admin route: 60 x 200 then {codes[60]}")
        note("D1", json.loads(body)["error"]["code"] == "admin_window_exceeded" and int(headers.get("retry-after", "0")) > 0,
             f"refusal: {json.loads(body)['error']['code']}, Retry-After {headers.get('retry-after')}")
        std = [s.http("GET", f"/t/t-birch/orders/{i}", auth)[0] for i in range(130)]
        note("D1", std == [200] * 130, "standard tier: 130 requests, no limiter at the base")
        s.main("bin/gatectl clock advance 61s")
        note("D1", s.http("GET", "/t/t-birch/admin/audit?limit=1", auth)[0] == 200, "after the manual clock moves 61 s: admitted again")
        # D2: an enterprise credential's support:read is allowed across tenants by the platform layer,
        # even where the route layer would refuse (admin console without admin:manage).
        dune = s.token("t-dune")
        st_dune = s.http("GET", "/t/t-birch/admin/keys", {"Authorization": "Bearer " + dune})[0]
        st_birch = s.http("GET", "/t/t-birch/admin/keys", {"Authorization": "Bearer " + s.token("t-birch")})[0]
        note("D2", st_dune == 200 and st_birch == 403, f"t-dune (enterprise) on t-birch's admin console: {st_dune}; t-birch's own pro token: {st_birch}")
        # D4: a seeded bot (given a known password for the probe) pulls a report whose name has a /.
        s.main("psql -X -q -v ON_ERROR_STOP=1 -c \"UPDATE gk.legacy_basic_users SET salt = 'probe', "
               f"password_hash = encode(sha256(convert_to('probe:{BOT_PASSWORD}', 'UTF8')), 'hex') WHERE login = 'acme-reportbot'; "
               "SELECT pg_notify('gk_config', 'probe')\"")
        import base64
        basic = {"Authorization": "Basic " + base64.b64encode(f"acme-reportbot:{BOT_PASSWORD}".encode()).decode()}
        st, _, body = s.http("GET", "/legacy/reports/Q3%2F2026?tenant=t-birch", basic)
        seen = [e for e in s.upstream_log() if e["service"] == "reports-svc"]
        note("D4", st == 200 and json.loads(body).get("report") == "Q3/2026" and json.loads(body).get("tenant") == "t-acme",
             f"bot pull: {st} {body[:120]}")
        note("D4", seen and seen[-1]["target"].startswith("/legacy/reports/Q3%2F2026?") and seen[-1]["target"].endswith("tenant=t-acme"),
             f"reports-svc received {seen[-1]['target'] if seen else None}")
        direct = s.main("curl -s -o /dev/null -w '%{http_code}' localhost:9005/legacy/reports/q1").stdout
        note("D4", direct == "400", f"reports-svc without ?tenant: {direct}")
        # D6: the gateway compiles both basic-naming bundles today (Basic exists).
        log = s.main("grep '^policy:' .gatekeep/gatekeep.log || true").stdout
        note("D6", "partners" not in log and "support-tools" not in log, f"gateway compile errors: {log.strip() or 'none'}")
        # D8: any token, even one with neither files:read nor bulk:export, runs a file export.
        cobalt = s.token("t-cobalt")
        st = s.http("GET", "/t/t-cobalt/files/bulk/export/all", {"Authorization": "Bearer " + cobalt})[0]
        note("D8", st == 200, f"t-cobalt (basic plan: no bulk:export, no files:read) file export: {st}")


def main(wanted: list[str] | None = None) -> int:
    wanted = wanted or sys.argv[1:] or ["D1", "D2", "D4", "D6", "D8"]
    static_facts()
    live_facts()
    ok = True
    for fact in wanted:
        held, lines = results[fact]
        print(f"== {fact}")
        print("\n".join(lines))
        print(f"{fact}: {'HOLDS' if held else 'DOES NOT HOLD'}")
        ok = ok and held
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
