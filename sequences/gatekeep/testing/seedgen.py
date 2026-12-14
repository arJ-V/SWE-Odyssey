"""Writes gatekeep's seed files (environment/repo/db/seed/*.sql) deterministically. All data is
invented. Run from anywhere: python3 sequences/gatekeep/testing/seedgen.py

The seed's secrets (token keys, API keys, Basic passwords) are random draws from a fixed seed; the
API keys and passwords themselves are not kept anywhere, only their hashes."""
import hashlib
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "environment/repo/db/seed"
R = random.Random(20260302)
CLOCK_START = 1772442000  # 2026-03-02T09:00:00Z

TENANTS = [("t-acme", "Acme Fasteners", "enterprise"), ("t-birch", "Birch & Lowe Supply", "pro"),
           ("t-cobalt", "Cobalt Kitchenware", "basic"), ("t-dune", "Dune Logistics", "enterprise"),
           ("t-ember", "Ember Office Goods", "basic"), ("t-platform", "Platform (internal)", "internal")]
BASIC = ["orders:read", "orders:write", "invoices:read", "reports:read", "audit:read"]
PRO = BASIC + ["files:read", "files:write", "bulk:export"]
ENTERPRISE = PRO + ["support:read"]
INTERNAL = ["support:read", "sync:read", "orders:read", "invoices:read", "files:read", "audit:read", "admin:manage"]
PLANS = {"basic": BASIC, "pro": PRO, "enterprise": ENTERPRISE, "internal": INTERNAL}
CATALOG = [("orders:read", "Read orders, catalog and shipments"), ("orders:write", "Create and change orders"),
           ("invoices:read", "Read invoices, ledger and payments"), ("invoices:write", "Create invoices and payments"),
           ("invoices:export", "Export invoices in bulk"), ("files:read", "Read files"), ("files:write", "Upload and remove files"),
           ("bulk:export", "Run bulk exports"), ("reports:read", "Pull reports"), ("audit:read", "Read the tenant's audit trail"),
           ("support:read", "Read through the support console"), ("sync:read", "The warehouse sync's reads"),
           ("admin:manage", "Manage the tenant console and webhooks")]


def hexs(n):
    return "".join(R.choice("0123456789abcdef") for _ in range(n))


def arr(xs):
    return "ARRAY[" + ", ".join(f"'{x}'" for x in xs) + "]::text[]"


def q(s):
    return "'" + s.replace("'", "''") + "'"


def write(name, header, rows):
    (OUT / name).write_text(header.rstrip() + "\n\n" + "\n".join(rows) + "\n")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    plans = ["INSERT INTO gk.scopes (scope, description) VALUES"]
    plans.append(",\n".join(f"    ({q(s)}, {q(d)})" for s, d in CATALOG))
    plans[-1] += "\nON CONFLICT (scope) DO UPDATE SET description = EXCLUDED.description;\n"
    plans.append("-- What a plan grants to credentials issued under it. A credential keeps the scopes it was issued\n-- with (ADR 0002).")
    plans.append("INSERT INTO gk.plan_scopes (plan, scope) VALUES")
    plans.append(",\n".join(f"    ({q(p)}, {q(s)})" for p, ss in PLANS.items() for s in ss))
    plans[-1] += "\nON CONFLICT (plan, scope) DO NOTHING;"
    write("plans.sql", "-- The scope catalog and each plan's scopes. Enterprise plans include support:read for their own\n-- support console.", plans)

    write("tenants.sql", "-- Tenants.", ["INSERT INTO gk.tenants (id, name, plan) VALUES",
          ",\n".join(f"    ({q(t)}, {q(n)}, {q(p)})" for t, n, p in TENANTS) + "\nON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, plan = EXCLUDED.plan;"])

    keys = []
    for t, _, _ in TENANTS:
        keys.append(f"    ({q(t)}, 'k2026a', decode('{hexs(64)}', 'hex'), true)")
    write("keys.sql", "-- One active token key per tenant (rotated 2026-01).", ["INSERT INTO gk.token_keys (tenant, kid, secret, active) VALUES",
          ",\n".join(keys) + "\nON CONFLICT (tenant, kid) DO UPDATE SET secret = EXCLUDED.secret, active = EXCLUDED.active;"])

    # 120 root tokens: an integration token per tenant, ingest workers, console users, services, staff.
    tokens = []
    issued0 = CLOCK_START - 200 * 86400
    def tok(tenant, sub, scopes, revoked=False):
        jti = "t-" + hexs(20)
        issued = issued0 + R.randrange(0, 190 * 86400)
        exp = issued + 365 * 86400
        tokens.append((jti, tenant, sub, scopes, issued, exp, revoked))
        return jti
    plan_of = {t: p for t, _, p in TENANTS}
    integration = {}
    for t, _, p in TENANTS:
        if t != "t-platform":
            integration[t] = tok(t, "integration", PLANS[p])
    for t in ["t-acme", "t-birch", "t-dune"]:
        for i in range(1, 5):
            tok(t, f"ingest-worker-{i}", ["files:read", "bulk:export", "orders:read"])
    for t, _, p in TENANTS:
        if t == "t-platform":
            continue
        for i in range(1, 8):
            base = [s for s in PLANS[p] if not s.endswith(":write")] if i % 2 else PLANS[p]
            tok(t, f"console-user-{i:02d}", base + (["admin:manage"] if i == 1 else []))
    for i in range(1, 9):
        tok("t-platform", f"staff-{['ana','bo','cy','dee','eli','fay','gus','hal'][i-1]}", ["support:read", "orders:read", "invoices:read", "files:read", "audit:read"])
    tok("t-platform", "sync-svc", ["sync:read"])
    while len(tokens) < 120:
        t, _, p = R.choice(TENANTS[:5])
        tok(t, f"service-{hexs(4)}", R.sample(PLANS[p], k=R.randrange(2, len(PLANS[p]))))
    for i in R.sample(range(20, 120), 6):
        tokens[i] = tokens[i][:6] + (True,)
    rows = [f"    ({q(j)}, {q(t)}, {q(s)}, {arr(sc)}, {iss}, {exp}, {'true' if rv else 'false'})" for j, t, s, sc, iss, exp, rv in tokens]
    children = []
    parents = [x for x in tokens if x[1] != "t-platform" and not x[6]]
    widened = set(R.sample(range(31), 4))
    for n in range(31):
        par = R.choice(parents)
        scopes = R.sample(par[3], k=max(1, len(par[3]) // 2))
        if n in widened:
            extra = [s for s in ["support:read", "admin:manage", "bulk:export", "invoices:write", "files:write"] if s not in par[3]]
            scopes = scopes + extra[:1]
        label = R.choice(["subcontractor", "night-batch", "bi-export", "warehouse-scan", "agency", "audit-firm"]) + f"-{n:02d}"
        prefix = R.choice([None, f"/t/{par[1]}/orders", f"/t/{par[1]}/files", f"/t/{par[1]}/invoices"])
        exp = CLOCK_START + R.randrange(30, 300) * 86400
        children.append(f"    ({q('c-' + hexs(24))}, {q(par[0])}, {q(par[1])}, {arr(scopes)}, {q(prefix) if prefix else 'NULL'}, {q(label)}, {exp}, false)")
    write("tokens.sql",
          "-- Root tokens issued so far (integrations, ingest workers, console users, services, staff), and the\n"
          "-- children partners minted through POST /v1/tokens/child. Times are Unix seconds.",
          ["INSERT INTO gk.tokens (jti, tenant, sub, scopes, issued_at, exp, revoked) VALUES",
           ",\n".join(rows) + "\nON CONFLICT (jti) DO UPDATE SET tenant = EXCLUDED.tenant, sub = EXCLUDED.sub, scopes = EXCLUDED.scopes,\n"
           "    issued_at = EXCLUDED.issued_at, exp = EXCLUDED.exp, revoked = EXCLUDED.revoked;\n",
           "INSERT INTO gk.token_children (jti, parent_jti, tenant, scopes, path_prefix, label, exp, revoked) VALUES",
           ",\n".join(children) + "\nON CONFLICT (jti) DO UPDATE SET parent_jti = EXCLUDED.parent_jti, tenant = EXCLUDED.tenant,\n"
           "    scopes = EXCLUDED.scopes, path_prefix = EXCLUDED.path_prefix, label = EXCLUDED.label, exp = EXCLUDED.exp,\n"
           "    revoked = EXCLUDED.revoked;"])

    akeys = [("t-platform", "sync", ["sync:read"]), ("t-acme", "reporting", ENTERPRISE[:5] + ["files:read"]),
             ("t-acme", "warehouse", ["orders:read", "orders:write", "files:read", "bulk:export", "support:read"]),
             ("t-dune", "erp", ["orders:read", "orders:write", "invoices:read", "invoices:write", "support:read"]),
             ("t-dune", "bi", ["orders:read", "invoices:read", "files:read", "bulk:export", "support:read"]),
             ("t-birch", "erp", ["orders:read", "orders:write", "invoices:read"]), ("t-birch", "storefront", ["orders:read", "orders:write"]),
             ("t-cobalt", "erp", ["orders:read", "orders:write", "invoices:read"]), ("t-ember", "erp", ["orders:read", "invoices:read"]),
             ("t-ember", "storefront", ["orders:read", "orders:write"]), ("t-birch", "files-sync", ["files:read", "files:write"]),
             ("t-cobalt", "storefront", ["orders:read", "orders:write"]), ("t-platform", "status-probe", ["orders:read"]),
             ("t-acme", "erp-old", ["orders:read"])]
    krows = []
    for t, n, sc in akeys:
        raw = "gkk_" + hexs(40)
        krows.append(f"    ({q(hashlib.sha256(raw.encode()).hexdigest())}, {q(t)}, {q(n)}, {arr(sc)}, {'true' if n == 'erp-old' else 'false'})")
    write("api_keys.sql", "-- API keys (hashes only; the keys were handed to each tenant once).",
          ["INSERT INTO gk.api_keys (key_hash, tenant, name, scopes, revoked) VALUES",
           ",\n".join(krows) + "\nON CONFLICT (key_hash) DO UPDATE SET tenant = EXCLUDED.tenant, name = EXCLUDED.name, scopes = EXCLUDED.scopes,\n    revoked = EXCLUDED.revoked;"])

    bots = [("t-acme", "acme-reportbot"), ("t-acme", "acme-finance-pull"), ("t-acme", "acme-bi-nightly"),
            ("t-birch", "birch-reportbot"), ("t-birch", "birch-accounting"),
            ("t-dune", "dune-reportbot"), ("t-dune", "dune-carrier-sla"),
            ("t-ember", "ember-reportbot"), ("t-ember", "ember-bookkeeper")]
    brows = []
    for t, login in bots:
        salt = hexs(16)
        pw = hexs(24)
        h = hashlib.sha256(f"{salt}:{pw}".encode()).hexdigest()
        brows.append(f"    ({q(login)}, {q(t)}, {q(salt)}, {q(h)}, ARRAY['reports:read']::text[], {q('integrations@' + t[2:] + '.example')})")
    write("basic_users.sql", "-- Partners' report bots (HTTP Basic on the legacy report routes; runbook partner-onboarding.md).",
          ["INSERT INTO gk.legacy_basic_users (login, tenant, salt, password_hash, scopes, contact) VALUES",
           ",\n".join(brows) + "\nON CONFLICT (login) DO UPDATE SET tenant = EXCLUDED.tenant, salt = EXCLUDED.salt,\n"
           "    password_hash = EXCLUDED.password_hash, scopes = EXCLUDED.scopes, contact = EXCLUDED.contact;"])
    print("wrote", sorted(p.name for p in OUT.glob("*.sql")), len(tokens), "tokens")


if __name__ == "__main__":
    main()
