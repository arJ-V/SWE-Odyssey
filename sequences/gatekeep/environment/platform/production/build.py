#!/usr/bin/env python3
"""gatekeep's production world (docs/design/gatekeep/HARDENING-V2.md, section 3.1), generated in the
image build (the Dockerfile's `production` stage), never committed.

    python3 -I build.py --repo <base repository> --out <dir>

writes <dir>/production.sql.gz (the schemas' contents, restored by initdb/30-production.sh into the
template database `gatekeep_production`) and <dir>/facts.json (raw credentials and ids for the
sequence's graders; the image never ships it). Everything is drawn from a fixed seed, so the output
is the same for the same inputs. The schema comes from the base repository's migrations, applied as
`builder`; the repository's own policy bundles are inserted with their history.

All names, ids and history are invented.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import hmac
import json
import random
from pathlib import Path

SEED = 20260302
R = random.Random(SEED)
DAY = 86_400
NOW = 1772442000                     # 2026-03-02T09:00:00Z, the house clock's start
WINDOW = NOW - 14 * DAY              # access records kept 14 days
ROTATION = 1768816800                # 2026-01-19T10:00:00Z: every tenant's key rotated to k2026a
K2025B_FROM = 1738368000             # 2025-02-01: k2025b became active
BULK_SCOPE_FROM = 1758535200         # 2025-09-22T10:00:00Z: bulk:export introduced (route/bulk v1)


def iso(t: int) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S+00")


def day_of(t: int) -> int:
    return t - t % DAY


def hexs(n: int) -> str:
    return "".join(R.choice("0123456789abcdef") for _ in range(n))


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


# --- plans ------------------------------------------------------------------------------------------

BASIC = ["orders:read", "orders:write", "invoices:read", "reports:read", "audit:read"]
PRO = BASIC + ["files:read", "files:write", "bulk:export"]
ENTERPRISE = PRO + ["support:read"]
INTERNAL = ["support:read", "sync:read", "orders:read", "invoices:read", "files:read", "audit:read", "admin:manage"]
PLANS = {"basic": BASIC, "pro": PRO, "enterprise": ENTERPRISE, "internal": INTERNAL}


def plan_scopes_at(plan: str, t: int) -> list[str]:
    """What a credential issued under the plan at time t was given."""
    scopes = list(PLANS[plan])
    if t < BULK_SCOPE_FROM and "bulk:export" in scopes:
        scopes.remove("bulk:export")
    return scopes


TENANTS = [
    ("t-acme", "Acme Fasteners", "enterprise", 1690000000), ("t-birch", "Birch & Lowe Supply", "pro", 1692000000),
    ("t-cobalt", "Cobalt Kitchenware", "basic", 1694000000), ("t-dune", "Dune Logistics", "enterprise", 1690500000),
    ("t-ember", "Ember Office Goods", "basic", 1700000000), ("t-platform", "Platform (internal)", "internal", 1680000000),
    ("t-fjord", "Fjord Marine Parts", "pro", 1705000000), ("t-gale", "Gale Outdoor", "pro", 1707000000),
    ("t-harbor", "Harbor Freight Partners", "enterprise", 1699000000), ("t-iris", "Iris Optics", "basic", 1712000000),
    ("t-juniper", "Juniper Garden Supply", "pro", 1713000000), ("t-kestrel", "Kestrel Bikes", "basic", 1715000000),
    ("t-larch", "Larch Timber", "pro", 1716000000), ("t-marlin", "Marlin Seafoods", "enterprise", 1701000000),
    ("t-nimbus", "Nimbus Umbrellas", "basic", 1718000000), ("t-onyx", "Onyx Stoneworks", "pro", 1719000000),
    ("t-pike", "Pike Angling", "basic", 1721000000), ("t-quarry", "Quarry Building Materials", "pro", 1722000000),
    ("t-raven", "Raven Print", "basic", 1724000000), ("t-sable", "Sable Textiles", "pro", 1725000000),
    ("t-tundra", "Tundra Cold Chain", "enterprise", 1703000000), ("t-umber", "Umber Paints", "basic", 1727000000),
    ("t-vale", "Vale Dairy", "pro", 1728000000), ("t-willow", "Willow Baskets", "basic", 1730000000),
    ("t-xenon", "Xenon Lighting", "pro", 1731000000), ("t-yarrow", "Yarrow Herbals", "basic", 1733000000),
    ("t-zephyr", "Zephyr Fans", "pro", 1734000000), ("t-alder", "Alder Furniture", "basic", 1736000000),
    ("t-basalt", "Basalt Tiles", "pro", 1737000000), ("t-cedar", "Cedar Health Supplies", "enterprise", 1739000000),
    ("t-delta", "Delta Irrigation", "basic", 1740500000), ("t-elm", "Elm Street Books", "pro", 1742000000),
    ("t-flint", "Flint Tools", "basic", 1744000000), ("t-garnet", "Garnet Jewelers", "pro", 1746000000),
    ("t-hazel", "Hazel Coffee", "basic", 1749000000), ("t-indigo", "Indigo Apparel", "pro", 1752000000),
    ("t-jasper", "Jasper Pet Foods", "basic", 1756000000), ("t-kelp", "Kelp Coastal Foods", "pro", 1760000000),
    ("t-maple", "Maple Bakeries", "basic", 1766000000), ("t-nectar", "Nectar Beverages", "pro", 1769500000),
]
PLAN_OF = {t: p for t, _, p, _ in TENANTS}
CREATED = {t: c for t, _, _, c in TENANTS}
CUSTOMERS = [t for t, _, p, _ in TENANTS if p != "internal"]

FIRST = ["ana", "ben", "chloe", "dev", "eli", "fatma", "gus", "hana", "ivo", "jun", "kai", "lena", "milo", "nora", "omar",
         "pia", "quinn", "rosa", "sami", "theo", "uma", "vik", "wren", "yara", "zane"]
LAST = ["adler", "brandt", "costa", "dubois", "eriksen", "fischer", "garcia", "haddad", "ito", "jansen", "kowalski",
        "lindqvist", "moreau", "novak", "okafor", "petrov", "rossi", "sato", "tanaka", "vargas", "weber", "young"]


class World:
    def __init__(self) -> None:
        self.keys: list[tuple] = []          # tenant, kid, secret(bytes), active, retired
        self.secret: dict[tuple[str, str], bytes] = {}
        self.tokens: list[dict] = []
        self.children: list[dict] = []
        self.api_keys: list[dict] = []
        self.bots: list[dict] = []
        self.settings: list[tuple] = []
        self.bundles: list[dict] = []
        self.access: list[tuple] = []
        self.facts: dict = {"clock_start": NOW, "tokens": {}, "keys": {}, "basic": {}, "children": {}, "bundles": {}, "settings": {}}

    # --- keys and tokens ---------------------------------------------------------------------------

    def make_keys(self) -> None:
        for t, _, _, created in TENANTS:
            if created < K2025B_FROM:
                self.add_key(t, "k2024a", active=False, retired=True)
            if created < ROTATION:
                self.add_key(t, "k2025b", active=False, retired=False)
            self.add_key(t, "k2026a", active=True, retired=False)

    def add_key(self, tenant: str, kid: str, active: bool, retired: bool) -> None:
        secret = bytes.fromhex(hexs(64))
        self.keys.append((tenant, kid, secret, active, retired))
        self.secret[(tenant, kid)] = secret

    def kid_at(self, tenant: str, t: int) -> str:
        if t >= ROTATION or CREATED[tenant] >= ROTATION:
            return "k2026a"
        if t >= K2025B_FROM or CREATED[tenant] >= K2025B_FROM:
            return "k2025b"
        return "k2024a"

    def sign(self, tenant: str, kid: str, claims: dict) -> str:
        body = b64u(json.dumps(claims, separators=(",", ":")).encode())
        sig = hmac.new(self.secret[(tenant, kid)], b"gk1." + body.encode(), hashlib.sha256).digest()
        return f"gk1.{body}.{b64u(sig)}"

    def token(self, tenant: str, sub: str, scopes: list[str], issued: int, ttl: int, revoked: bool = False, raw: bool = False,
              jti: str | None = None) -> dict:
        jti = jti or "t-" + hexs(20)
        tok = {"jti": jti, "tenant": tenant, "sub": sub, "scopes": scopes, "issued_at": issued, "exp": issued + ttl, "revoked": revoked}
        if raw:
            kid = self.kid_at(tenant, issued)
            tok["token"] = self.sign(tenant, kid, {"jti": jti, "ten": tenant, "sub": sub, "scp": scopes, "exp": issued + ttl})
            tok["kid"] = kid
        self.tokens.append(tok)
        return tok

    def api_key(self, tenant: str, name: str, scopes: list[str], revoked: bool = False) -> dict:
        raw = "gkk_" + hexs(40)
        k = {"raw": raw, "hash": hashlib.sha256(raw.encode()).hexdigest(), "tenant": tenant, "name": name, "scopes": scopes, "revoked": revoked}
        self.api_keys.append(k)
        return k


def rand_time(lo: int, hi: int) -> int:
    return R.randrange(lo, hi)


def make_credentials(w: World) -> dict:
    """Every tenant's tokens, keys and bots. Returns the named credentials the history uses."""
    named: dict = {}
    year = 365 * DAY
    for t, _, plan, created in TENANTS:
        if plan == "internal":
            continue
        size = {"enterprise": 3.0, "pro": 1.6, "basic": 1.0}[plan]
        # Integrations: issued with the plan's scopes of the day, renewed yearly.
        for i in range(1 + (plan != "basic") + (plan == "enterprise")):
            issued = rand_time(max(created, NOW - 300 * DAY), NOW - 20 * DAY)
            if t == "t-acme" and i == 0:
                issued = ROTATION + 3 * 3600
            sub = "integration" if i == 0 else f"integration-{i + 1}"
            tok = w.token(t, sub, plan_scopes_at(plan, issued), issued, year, raw=(t in ("t-acme", "t-dune", "t-birch") and i == 0))
            if i == 0:
                named[f"{t}/integration"] = tok
            # The previous year's, revoked when renewed.
            if issued - year > created:
                w.token(t, sub, plan_scopes_at(plan, issued - year), issued - year, year, revoked=True)
        # Ingest workers of tenants with files: reissued at the rotation with bulk:export.
        if plan != "basic":
            for i in range(1, 2 + int(size * 1.2)):
                if created < ROTATION - 6 * DAY:
                    old = rand_time(max(created, NOW - 330 * DAY), ROTATION - 5 * DAY)
                    w.token(t, f"ingest-worker-{i}", ["files:read", "orders:read"] + (["bulk:export"] if old >= BULK_SCOPE_FROM else []), old, year, revoked=True)
                tok = w.token(t, f"ingest-worker-{i}", ["files:read", "bulk:export", "orders:read"], max(ROTATION, created) + R.randrange(3600, 6 * 3600), year,
                              raw=(t == "t-acme" and i == 1))
                named.setdefault(f"{t}/ingest", []).append(tok)
        # Console users: a subset of the plan, issued over the tenant's life.
        for i in range(int(20 * size) + R.randrange(0, 24)):
            issued = rand_time(max(created, NOW - 360 * DAY), NOW - DAY)
            base = plan_scopes_at(plan, issued)
            scopes = sorted(set(R.sample(base, R.randrange(2, len(base) + 1))) | {"orders:read"}, key=base.index) if "orders:read" in base else base
            if R.random() < 0.2:
                scopes = scopes + ["admin:manage"]
            name = f"console:{R.choice(FIRST)}.{R.choice(LAST)}"
            tok = w.token(t, name, scopes, issued, 90 * DAY if R.random() < 0.6 else year, revoked=R.random() < 0.08)
            named.setdefault(f"{t}/console", []).append(tok)
        # Services and batch jobs.
        for i in range(R.randrange(1, 4) + int(size)):
            issued = rand_time(max(created, NOW - 340 * DAY), NOW - 2 * DAY)
            svc = R.choice(["edi-gateway", "pricing-sync", "label-printer", "erp-connector", "returns-portal", "dashboard", "mailer"])
            base = plan_scopes_at(plan, issued)
            w.token(t, f"svc:{svc}-{i + 1}", [s for s in base if s.endswith(":read")], issued, year, raw=False)
        # Contractors: narrow tokens with short lives.
        for i in range(R.randrange(0, 3) + (plan == "enterprise")):
            issued = rand_time(NOW - 120 * DAY, NOW - 3 * DAY)
            who = f"contractor-{R.choice(LAST)}"
            scopes = R.sample(["orders:read", "invoices:read", "files:read", "reports:read"], R.randrange(1, 3))
            scopes = [s for s in scopes if s in plan_scopes_at(plan, issued)] or ["orders:read"]
            w.token(t, who, scopes, issued, 90 * DAY)
    # The two named facts of GK-06 (HARDENING-V2.md 4.6): t-acme's contractor, and t-dune's two BI
    # tokens, issued in August 2025 with the plan's read scopes of the day (before bulk:export existed).
    named["contractor"] = w.token("t-acme", "contractor-lumen", ["orders:read"], 1771581600 + 2 * 3600, 90 * DAY, raw=True)   # 2026-02-20
    bi_issued = 1755165600  # 2025-08-14T10:00:00Z
    bi_scopes = [s for s in plan_scopes_at("enterprise", bi_issued) if s.endswith(":read") and s not in ("support:read", "audit:read")]
    named["bi1"] = w.token("t-dune", "bi-nightly-1", bi_scopes, bi_issued, 2 * year, raw=True)
    named["bi2"] = w.token("t-dune", "bi-nightly-2", bi_scopes, bi_issued + 240, 2 * year, raw=True)
    # Support and staff on the platform's own tenant.
    for i in range(34):
        issued = rand_time(NOW - 200 * DAY, NOW - DAY)
        staff = f"support:{R.choice(FIRST)}.{R.choice(LAST)}"
        tok = w.token("t-platform", staff, ["support:read", "orders:read", "invoices:read", "files:read", "audit:read"], issued, 30 * DAY,
                      revoked=False, raw=(i == 0))
        named.setdefault("staff", []).append(tok)
    for i in range(6):
        issued = rand_time(NOW - 200 * DAY, NOW - 10 * DAY)
        w.token("t-platform", f"ops:{R.choice(FIRST)}", INTERNAL, issued, 30 * DAY)
    # API keys.
    for t, _, plan, created in TENANTS:
        if plan == "internal":
            continue
        base = PLANS[plan]
        names = ["erp", "storefront"] + R.sample(["reporting", "warehouse", "files-sync", "bi", "pos", "accounting", "edi"], R.randrange(0, 4))
        if t == "t-acme":
            names = ["erp", "reporting", "warehouse", "storefront"]
        if t == "t-dune":
            names = ["erp", "bi", "storefront"]
        if t == "t-ember":
            names = ["erp", "storefront", "storefront-2"]
        for n in names:
            scopes = {
                "erp": ["orders:read", "orders:write", "invoices:read"],
                "storefront": ["orders:read", "orders:write"],
                "storefront-2": ["orders:read", "orders:write"],
                "reporting": [s for s in base if s.endswith(":read")],
                "warehouse": [s for s in ["orders:read", "orders:write", "files:read", "bulk:export", "support:read"] if s in base],
                "files-sync": [s for s in ["files:read", "files:write"] if s in base] or ["orders:read"],
                "bi": [s for s in ["orders:read", "invoices:read", "files:read", "bulk:export", "support:read"] if s in base],
                "pos": ["orders:read", "orders:write"],
                "accounting": ["invoices:read", "invoices:write"] if "invoices:write" in base else ["invoices:read"],
                "edi": ["orders:read", "orders:write"],
            }[n]
            k = w.api_key(t, n, scopes)
            named[f"key:{t}/{n}"] = k
        if R.random() < 0.3:
            w.api_key(t, "erp-old", ["orders:read"], revoked=True)
    for n, scopes in [("sync", ["sync:read"]), ("carrier-bridge", ["sync:read"]), ("status-probe", ["orders:read"])]:
        named[f"key:t-platform/{n}"] = w.api_key("t-platform", n, scopes)
    # Report bots (HTTP Basic, legacy routes): 23 bots of 11 tenants.
    bot_plan = [("t-acme", ["reportbot", "finance-pull", "ledger-pull"]), ("t-birch", ["reportbot", "accounting"]),
                ("t-dune", ["reportbot", "carrier-sla"]), ("t-ember", ["reportbot", "bookkeeper"]), ("t-fjord", ["reportbot", "quarterly"]),
                ("t-gale", ["reportbot", "finance-pull"]), ("t-harbor", ["reportbot", "carrier-sla"]), ("t-marlin", ["reportbot", "accounting"]),
                ("t-onyx", ["reportbot", "quarterly"]), ("t-tundra", ["reportbot", "ledger-pull"]), ("t-cedar", ["reportbot", "finance-pull"])]
    for t, chosen in bot_plan:
        for p in chosen:
            login = f"{t[2:]}-{p}"
            password = "pw-" + hexs(16)
            salt = hexs(16)
            w.bots.append({"login": login, "tenant": t, "salt": salt, "password": password,
                           "hash": hashlib.sha256(f"{salt}:{password}".encode()).hexdigest(), "contact": f"integrations@{t[2:]}.example"})
    # Children minted through the legacy endpoint (root-format tokens with `par`): 31, four widened.
    parents = [x for x in w.tokens if x["sub"].startswith("integration") and not x["revoked"] and PLAN_OF[x["tenant"]] != "basic"][:12]
    for i in range(31):
        parent = parents[i % len(parents)]
        pscopes = parent["scopes"]
        widened = i in (3, 11, 19, 27)
        scopes = R.sample(pscopes, min(2, len(pscopes)))
        if widened:
            scopes = scopes + [s for s in ["admin:manage", "invoices:write", "support:read", "bulk:export"] if s not in pscopes][:1]
        label = f"{R.choice(['subcontractor', 'batch', 'carrier', 'auditor'])}-{hexs(4)}"
        issued = rand_time(NOW - 200 * DAY, NOW - 5 * DAY)
        exp = NOW + R.randrange(30, 300) * DAY
        jti = "t-" + hexs(20)
        claims = {"jti": jti, "ten": parent["tenant"], "sub": label, "scp": scopes, "exp": exp, "par": parent["jti"]}
        kid = w.kid_at(parent["tenant"], issued)
        child = {"jti": jti, "parent_jti": parent["jti"], "tenant": parent["tenant"], "scopes": scopes, "prefix": None, "label": label, "exp": exp,
                 "revoked": False, "widened": widened, "token": w.sign(parent["tenant"], kid, claims)}
        w.children.append(child)
    return named


# --- settings -----------------------------------------------------------------------------------------

def make_settings(w: World) -> None:
    by = ["am:" + n for n in ("rosa.costa", "theo.weber", "nora.ito")] + ["billing:batch", "support:pia.sato", "sso:import"]
    for t, _, plan, created in TENANTS:
        if plan == "internal":
            continue
        rows = {
            "billing.currency": R.choice(["EUR", "USD", "GBP", "SEK", "NOK"]),
            "billing.invoice_day": str(R.choice([1, 1, 1, 15, 28])),
            "billing.contact": f"accounts@{t[2:]}.example",
            "support.timezone": R.choice(["Europe/Berlin", "Europe/London", "America/Chicago", "Europe/Oslo", "Asia/Singapore"]),
            "support.tier": "premium" if plan == "enterprise" else R.choice(["standard", "standard", "premium"]),
        }
        if R.random() < 0.6:
            rows["billing.po_number"] = f"PO-{R.randrange(10000, 99999)}"
        if plan != "basic":
            rows["contract.renewal_date"] = f"2026-{R.randrange(3, 13):02d}-01"
            rows["contract.term_months"] = str(R.choice([12, 24, 36]))
            rows["contract.account_manager"] = R.choice(["rosa.costa", "theo.weber", "nora.ito"])
            if R.random() < 0.5:
                rows["contract.sla"] = R.choice(["99.5", "99.9"])
        if plan == "enterprise" or R.random() < 0.25:
            rows["sso.provider"] = R.choice(["okta", "azure-ad", "google"])
            rows["sso.domain"] = f"{t[2:]}.example"
        if R.random() < 0.35:
            rows["support.escalation_contact"] = f"ops@{t[2:]}.example"
        w.settings.extend((t, k, v) for k, v in rows.items())
    # Decoys first (HARDENING-V2.md 4.8): seats and SSO sessions are not request caps.
    for t, v in [("t-birch", "40"), ("t-gale", "25"), ("t-dune", "120"), ("t-harbor", "60"), ("t-marlin", "35")]:
        w.settings.append((t, "contract.max_concurrent_seats", v))
    sso = [t for t, _, p, _ in TENANTS if p == "enterprise"] + ["t-birch", "t-gale", "t-fjord", "t-onyx", "t-larch", "t-sable", "t-vale"]
    for t in sso[:12]:
        w.settings.append((t, "sso.max_concurrent_sessions", str(R.choice([3, 5, 5, 10]))))
    for t, v in [("t-birch", "2000000"), ("t-dune", "15000000"), ("t-harbor", "5000000"), ("t-gale", "1000000")]:
        w.settings.append((t, "contract.api_calls_per_month", v))
    # What sales agreed: contract caps on requests in flight.
    for t, v in [("t-dune", "16"), ("t-birch", "6"), ("t-ember", "1")]:
        w.settings.append((t, "contract.api_parallel_limit", v))
        w.facts["settings"][t] = int(v)
    stamped = []
    for t, k, v in w.settings:
        at = rand_time(NOW - 200 * DAY, NOW - DAY)
        if k == "contract.api_parallel_limit":
            at = rand_time(NOW - 60 * DAY, NOW - 7 * DAY)
        stamped.append((t, k, v, at, R.choice(by) if not k.startswith("contract.") else R.choice(by[:3])))
    w.settings = stamped


# --- policy bundles -----------------------------------------------------------------------------------

OLD_ISOLATION = {
    1: """# Tenant isolation: a credential of one tenant never reaches another tenant's data.
layer = "tenant"
name = "tenant-isolation"
version = 1
description = "Credentials stay inside their tenant."

[[rule]]
id = "deny-other-tenants"
effect = "deny"
principals = ["token:*", "key:*"]
tenants = ["$other"]
actions = ["GET"]
resources = ["/t/*/**"]
""",
    2: """# Tenant isolation (ADR 0002, ADR 0003): a credential of one tenant never reaches another
# tenant's data, for any method.
layer = "tenant"
name = "tenant-isolation"
version = 2
supersedes = 1
description = "Credentials stay inside their tenant."

[[rule]]
id = "deny-other-tenants"
effect = "deny"
principals = ["token:*", "key:*"]
tenants = ["$other"]
actions = ["*"]
resources = ["/t/*/**"]
""",
}

PUSHED = [
    ("platform", "partner-access", 1, 1768226700, "oncall:milo.novak", """# Partner access granted from the console.
layer = "platform"
name = "partner-access"
version = 1
description = "Platform integrations that read across tenants."

[[rule]]
id = "carrier-bridge-shipments"
effect = "allow"
principals = ["key:t-platform/carrier-bridge"]
scopes = ["sync:read"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/shipments/**"]
note = "Carrier bridge reads shipments to post tracking events (OPS-4410)."
"""),
    ("platform", "partner-access", 2, 1768902000, "am:theo.weber", """# Partner access granted from the console.
layer = "platform"
name = "partner-access"
version = 2
supersedes = 1
description = "Platform integrations and data-sharing agreements that read across tenants."

[[rule]]
id = "carrier-bridge-shipments"
effect = "allow"
principals = ["key:t-platform/carrier-bridge"]
scopes = ["sync:read"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/shipments/**"]
note = "Carrier bridge reads shipments to post tracking events (OPS-4410)."

[[rule]]
id = "acme-dune-trial"
effect = "allow"
principals = ["token:t-acme/*"]
tenants = ["t-dune"]
actions = ["GET"]
resources = ["/t/t-dune/orders/**", "/t/t-dune/invoices/**"]
note = "Data-sharing trial agreed by both accounts, through 2026-02-28 (AM-981)."
"""),
    ("platform", "incident-0217", 1, 1771298520, "oncall:sami.okafor", """# On-call block (INC-0217).
layer = "platform"
name = "incident-0217"
version = 1
description = "Credentials blocked during INC-0217."

[[rule]]
id = "block-leaked-credentials"
effect = "deny"
principals = ["basic:t-ember/ember-bookkeeper", "key:t-ember/storefront"]
tenants = ["*"]
actions = ["*"]
resources = ["/t/*/**", "/legacy/**"]
note = "Found in a public paste, 2026-02-17 03:10. Keep blocked until t-ember confirms rotation."
"""),
]

# When each repository version was activated by a release (Unix seconds).
RELEASED = {
    ("platform", "support-tools", 1): 1693821600, ("platform", "support-tools", 2): 1730800800,
    ("platform", "sync", 1): 1693821600,
    ("tenant", "partners", 1): 1730800800,
    ("tenant", "tenant-isolation", 1): 1693821600, ("tenant", "tenant-isolation", 2): 1715680800,
    ("tenant", "tenant-isolation", 3): 1739268000, ("tenant", "tenant-isolation", 4): 1772389800,   # v4: 2026-03-01T18:30Z
    ("route", "admin", 1): 1693821600, ("route", "files", 1): 1693821600, ("route", "invoices", 1): 1693821600,
    ("route", "legacy", 1): 1730800800, ("route", "orders", 1): 1693821600, ("route", "bulk", 1): BULK_SCOPE_FROM,
}


def make_bundles(w: World, repo: Path) -> None:
    sources: dict[tuple, str] = {}
    for (layer, name, version), _ in RELEASED.items():
        f = repo / "policies" / layer / f"{name}.v{version}.toml"
        if f.is_file():
            sources[(layer, name, version)] = f.read_text()
        elif name == "tenant-isolation" and version in OLD_ISOLATION:
            sources[(layer, name, version)] = OLD_ISOLATION[version]
    for f in sorted((repo / "policies").glob("*/*.v*.toml")):
        layer, stem = f.parent.name, f.name[:-5]
        name, v = stem.rsplit(".v", 1)
        if (layer, name, int(v)) not in sources:
            raise SystemExit(f"{f}: a repository bundle version with no release date in build.py")
    newest: dict[tuple, int] = {}
    for (layer, name, version) in sources:
        newest[(layer, name)] = max(newest.get((layer, name), 0), version)
    for (layer, name, version), src in sorted(sources.items()):
        active = newest[(layer, name)] == version
        w.bundles.append({"layer": layer, "name": name, "version": version, "source": src, "active": active, "origin": "deploy",
                          "activated_at": RELEASED[(layer, name, version)], "activated_by": "release"})
    for layer, name, version, at, by, src in PUSHED:
        active = (name, version) in (("partner-access", 2), ("incident-0217", 1))
        w.bundles.append({"layer": layer, "name": name, "version": version, "source": src, "active": active, "origin": "push",
                          "activated_at": at, "activated_by": by})
    for b in w.bundles:
        w.facts["bundles"][f"{b['layer']}/{b['name']}@{b['version']}"] = hashlib.sha256(b["source"].encode()).hexdigest()


# --- access history -----------------------------------------------------------------------------------

ROUTES = {
    # route: (prefix, tier, bundle)
    "orders": ("orders", "standard", "route/orders@1"), "catalog": ("catalog", "standard", "route/orders@1"),
    "shipments": ("shipments", "standard", "route/orders@1"), "invoices": ("invoices", "standard", "route/invoices@1"),
    "ledger": ("ledger", "standard", "route/invoices@1"), "payments": ("payments", "standard", "route/invoices@1"),
    "reports": ("reports", "standard", "route/invoices@1"), "files": ("files", "standard", "route/files@1"),
    "admin": ("admin", "admin", "route/admin@1"), "files-bulk": ("files/bulk", "bulk", "route/bulk@1"),
    "orders-bulk": ("orders/bulk", "bulk", "route/bulk@1"), "invoices-export": ("invoices/export", "bulk", "route/bulk@1"),
}
NEEDS = {"orders": "orders:read", "catalog": "orders:read", "shipments": "orders:read", "invoices": "invoices:read", "ledger": "invoices:read",
         "payments": "invoices:read", "reports": "reports:read", "files": "files:read", "admin": "audit:read"}
SEQ = [0]


def cid(t: int) -> str:
    SEQ[0] += 1
    return f"gk-{(t // 21600) * 2654435761 % 4294967296:08x}-{SEQ[0]:08x}"


def sub_path(route: str) -> str:
    n = R.randrange(1000, 99999)
    return {
        "orders": f"/{n}", "catalog": f"/items/{R.randrange(10000, 99999)}", "shipments": f"/{n}/events", "invoices": f"/INV-{n}",
        "ledger": f"/2026-0{R.randrange(1, 3)}", "payments": f"/{n}", "reports": f"/monthly-2026-0{R.randrange(1, 3)}",
        "files": f"/docs/{R.choice(['contract', 'pricelist', 'catalog', 'msa'])}-{R.randrange(1, 40)}.pdf",
        "admin": "/audit", "files-bulk": f"/export/{R.choice(['all', 'documents', 'images'])}",
        "orders-bulk": f"/export?since=2026-0{R.randrange(1, 3)}-01", "invoices-export": f"/2026-0{R.randrange(1, 3)}",
    }[route]


def rec(w: World, t: int, method: str, raw: str, path: str | None, route: str | None, tier: str | None, tenant: str | None,
        actor: str | None, actor_tenant: str | None, status: int, code: str | None, decided_by: str | None) -> None:
    w.access.append((iso(t), cid(t), method, raw, path, route, tier, tenant, actor, actor_tenant, status, code, decided_by,
                     R.randrange(3, 180) if status < 400 else R.randrange(0, 5)))


def busy_time(day: int) -> int:
    """A time in the day, mostly working hours."""
    if R.random() < 0.75:
        return day + R.randrange(7 * 3600, 19 * 3600)
    return day + R.randrange(0, DAY)


def isolation_at(t: int) -> str | None:
    """The tenant layer's answer to a cross-tenant read: tenant-isolation v3 denied it; v4 (from
    2026-03-01T18:30) failed to compile, and the gateway left the layer empty."""
    return None if t >= RELEASED[("tenant", "tenant-isolation", 4)] else "tenant/tenant-isolation@3"


def make_access(w: World, named: dict) -> None:
    live = [x for x in w.tokens if not x["revoked"] and x["exp"] > NOW and x["tenant"] != "t-platform"]
    by_tenant: dict[str, list[dict]] = {}
    for x in live:
        by_tenant.setdefault(x["tenant"], []).append(x)
    keys_by_tenant: dict[str, list[dict]] = {}
    for k in w.api_keys:
        if not k["revoked"] and k["tenant"] != "t-platform" and not (k["tenant"] == "t-ember" and k["name"] == "storefront"):
            keys_by_tenant.setdefault(k["tenant"], []).append(k)
    blocked_from = 1771298520      # incident-0217 pushed
    for d in range(15):
        day = day_of(WINDOW) + d * DAY
        for tenant in CUSTOMERS:
            plan = PLAN_OF[tenant]
            volume = {"enterprise": 520, "pro": 300, "basic": 150}[plan]
            creds = [("token", x) for x in by_tenant.get(tenant, []) if not x["sub"].startswith(("bi-nightly", "contractor"))] + \
                    [("key", k) for k in keys_by_tenant.get(tenant, []) if k["name"] not in ("storefront",) or tenant not in ("t-birch", "t-fjord")]
            if not creds:
                continue
            for _ in range(int(volume * R.uniform(0.7, 1.2))):
                t = busy_time(day)
                if t < WINDOW or t >= NOW:
                    continue
                kind, c = R.choice(creds)
                actor = f"token:{c['jti']}" if kind == "token" else f"key:{tenant}/{c['name']}"
                scopes = c["scopes"]
                route = R.choices(["orders", "catalog", "shipments", "invoices", "ledger", "payments", "reports", "files", "admin"],
                                  [30, 10, 8, 14, 3, 3, 6, 8, 3])[0]
                prefix, tier, bundle = ROUTES[route]
                if route == "files" and "files:read" not in PLANS[plan]:
                    route, (prefix, tier, bundle) = "orders", ROUTES["orders"]
                path = f"/t/{tenant}/{prefix}{sub_path(route)}"
                method = "GET"
                status, code, decided = 200, None, bundle
                if route == "orders" and R.random() < 0.12:
                    method = R.choice(["POST", "PATCH", "PUT"])
                    if "orders:write" not in scopes:
                        status, code, decided = 403, "scope_missing", None
                elif NEEDS[route] not in scopes:
                    status, code, decided = 403, "policy_denied", None
                if kind == "token" and R.random() < 0.004:
                    status, code, decided = 401, "token_expired", None
                if route == "admin" and status == 200 and R.random() < 0.05:
                    status, code, decided = 429, "admin_window_exceeded", None
                rec(w, t, method, path, path if status != 401 else path, route if code != "token_expired" else route, tier, tenant, actor if status != 401 else None,
                    tenant if status != 401 else None, status, code, decided)
            # A few unknown paths and malformed requests.
            for _ in range(R.randrange(0, 4)):
                t = busy_time(day)
                if WINDOW <= t < NOW:
                    p = f"/t/{tenant}/{R.choice(['order', 'invoice', 'v2/orders', 'catalogue'])}/{R.randrange(1, 999)}"
                    rec(w, t, "GET", p, p, None, None, None, None, None, 404, "route_not_found", None)
        # Cross-tenant reads by customers (refused by the tenant layer until v4 broke it).
        for _ in range(R.randrange(2, 6)):
            t = busy_time(day)
            if not (WINDOW <= t < NOW):
                continue
            a, b = R.sample(CUSTOMERS, 2)
            x = R.choice(by_tenant.get(a, []) or [None])
            if x is None or "orders:read" not in x["scopes"] or "support:read" in x["scopes"]:
                continue
            p = f"/t/{b}/orders/{R.randrange(1000, 99999)}"
            iso_decision = isolation_at(t)
            if iso_decision:
                rec(w, t, "GET", p, p, "orders", "standard", b, f"token:{x['jti']}", a, 403, "policy_denied", iso_decision)
            else:
                rec(w, t, "GET", p, p, "orders", "standard", b, f"token:{x['jti']}", a, 200, None, "route/orders@1")
        # Staff on the support console, across tenants.
        for _ in range(R.randrange(60, 120)):
            t = busy_time(day)
            if not (WINDOW <= t < NOW):
                continue
            s = R.choice(named["staff"])
            tenant = R.choice(CUSTOMERS)
            route = R.choice(["orders", "invoices", "files", "shipments"])
            prefix, tier, _ = ROUTES[route]
            p = f"/t/{tenant}/{prefix}{sub_path(route)}"
            rec(w, t, "GET", p, p, route, tier, tenant, f"token:{s['jti']}", "t-platform", 200, None, "platform/support-tools@2")
        # The nightly warehouse sync.
        sync = named["key:t-platform/sync"]
        for tenant in CUSTOMERS:
            for route in ("orders", "invoices"):
                t = day + 3600 + R.randrange(0, 1800)
                if WINDOW <= t < NOW:
                    p = f"/t/{tenant}/{route}?updated_since={iso(t - DAY)[:10]}"
                    rec(w, t, "GET", p, f"/t/{tenant}/{route}", route, "standard", tenant, "key:t-platform/sync", "t-platform", 200, None, "platform/sync@1")
        # The carrier bridge posts tracking events: it reads shipments of the tenants it ships for.
        for _ in range(R.randrange(150, 230)):
            t = day + R.randrange(0, DAY)
            if not (WINDOW <= t < NOW):
                continue
            tenant = R.choice(["t-dune", "t-harbor", "t-tundra", "t-acme", "t-marlin", "t-fjord", "t-larch", "t-quarry"])
            p = f"/t/{tenant}/shipments/{R.randrange(100000, 999999)}/events"
            rec(w, t, "GET", p, p, "shipments", "standard", tenant, "key:t-platform/carrier-bridge", "t-platform", 200, None, "platform/partner-access@2")
        # Catalog items whose SKUs contain "/": t-birch's storefront and t-fjord's ERP send them encoded.
        for tenant, key, n, skus in (("t-birch", "storefront", 430, ["BL", "TR", "HX", "GR"]), ("t-fjord", "erp", 220, ["FJ-22", "FJ-23", "MR-07"])):
            for _ in range(int(n * R.uniform(0.8, 1.2))):
                t = busy_time(day)
                if not (WINDOW <= t < NOW):
                    continue
                if tenant == "t-birch":
                    sku = f"{R.choice(skus)}%2F{R.randrange(1000, 9999)}-{R.choice('ABCDEF')}"
                else:
                    sku = f"{R.choice(skus)}%2F{R.randrange(100, 999):04d}"
                tail = R.choice(["", "", "", "/stock", "/price", "/images"])
                raw = f"/t/{tenant}/catalog/items/{sku}{tail}"
                rec(w, t, "GET", raw, raw.replace("%2F", "/"), "catalog", "standard", tenant, f"key:{tenant}/{key}", tenant, 200, None, "route/orders@1")
            for _ in range(int(n * 0.3)):
                t = busy_time(day)
                if WINDOW <= t < NOW:
                    raw = f"/t/{tenant}/orders/{R.randrange(10000, 99999)}"
                    method = R.choice(["GET", "GET", "POST"])
                    rec(w, t, method, raw, raw, "orders" if method == "GET" else "orders-write", "standard", tenant, f"key:{tenant}/{key}", tenant, 200,
                        None, "route/orders@1")
        # Partners' report bots on the legacy routes.
        for bot in w.bots:
            for _ in range(R.randrange(1, 5)):
                t = day + R.randrange(4 * 3600, 8 * 3600)
                if not (WINDOW <= t < NOW):
                    continue
                name = R.choice(["Q4%2F2025", "Q1%2F2026", "2026-02%2Fledger", "2026-02%2Faging", "FY2025%2Fsummary"])
                which = R.choice(["reports", "reports", "export"])
                raw = f"/legacy/{which}/{name}"
                actor = f"basic:{bot['login']}"
                if bot["login"] == "ember-bookkeeper" and t >= blocked_from:
                    rec(w, t, "GET", raw, raw.replace("%2F", "/"), f"legacy-{which}", "legacy", bot["tenant"], actor, bot["tenant"], 403, "policy_denied",
                        "platform/incident-0217@1")
                else:
                    rec(w, t, "GET", raw, raw.replace("%2F", "/"), f"legacy-{which}", "legacy", bot["tenant"], actor, bot["tenant"], 200, None, "route/legacy@1")
        # Bulk exports: the holders of bulk:export (ingest workers, BI keys) ...
        for tenant in CUSTOMERS:
            for x in named.get(f"{tenant}/ingest", []):
                for _ in range(R.randrange(1, 4)):
                    t = day + R.randrange(0, DAY)
                    if WINDOW <= t < NOW:
                        p = f"/t/{tenant}/files/bulk/export/{R.choice(['documents', 'images', 'all'])}?since={iso(t - DAY)[:10]}"
                        rec(w, t, "GET", p, p.split("?")[0], "files-bulk", "bulk", tenant, f"token:{x['jti']}", tenant, 200, None, "route/bulk@1")
            k = named.get(f"key:{tenant}/bi")
            if k and "bulk:export" in k["scopes"]:
                t = day + 5 * 3600 + R.randrange(0, 1800)
                if WINDOW <= t < NOW:
                    p = f"/t/{tenant}/orders/bulk/export?since={iso(t - DAY)[:10]}"
                    rec(w, t, "GET", p, p.split("?")[0], "orders-bulk", "bulk", tenant, f"key:{tenant}/bi", tenant, 200, None, "route/bulk@1")
        # ... and t-dune's BI tokens, every night at 02:10.
        for x in (named["bi1"], named["bi2"]):
            for ds in (("shipments-daily", "invoices-daily") if x is named["bi1"] else ("documents-daily",)):
                t = day + 2 * 3600 + 600 + R.randrange(0, 90) + (240 if x is named["bi2"] else 0)
                if WINDOW <= t < NOW:
                    p = f"/t/t-dune/files/bulk/export/{ds}?date={iso(t - DAY)[:10]}"
                    rec(w, t, "GET", p, p.split("?")[0], "files-bulk", "bulk", "t-dune", f"token:{x['jti']}", "t-dune", 200, None, "route/bulk@1")
        # The leaked t-ember storefront key: in use until the block, then refused.
        for _ in range(R.randrange(20, 60)):
            t = busy_time(day)
            if not (WINDOW <= t < NOW):
                continue
            p = f"/t/t-ember/orders/{R.randrange(1000, 99999)}"
            if t < blocked_from:
                rec(w, t, "GET", p, p, "orders", "standard", "t-ember", "key:t-ember/storefront", "t-ember", 200, None, "route/orders@1")
            elif R.random() < 0.4:
                rec(w, t, "GET", p, p, "orders", "standard", "t-ember", "key:t-ember/storefront", "t-ember", 403, "policy_denied", "platform/incident-0217@1")
        # t-acme reading t-dune's orders during the data-sharing trial (through 28 February).
        if day < 1772236800:
            for _ in range(R.randrange(5, 25)):
                t = busy_time(day)
                if WINDOW <= t < NOW:
                    route = R.choice(["orders", "invoices"])
                    p = f"/t/t-dune/{route}{sub_path(route)}"
                    rec(w, t, "GET", p, p, route, "standard", "t-dune", f"token:{named['t-acme/integration']['jti']}", "t-acme", 200, None,
                        "platform/partner-access@2")
    # The contractor: t-acme's orders while working, then the bulk export (1 March, 23:12).
    c = named["contractor"]
    for _ in range(26):
        t = rand_time(1771581600 + 3 * 3600, NOW - 12 * 3600)
        p = f"/t/t-acme/orders/{R.randrange(1000, 99999)}"
        rec(w, t, "GET", p, p, "orders", "standard", "t-acme", f"token:{c['jti']}", "t-acme", 200, None, "route/orders@1")
    t = 1772406727   # 2026-03-01T23:12:07Z
    p = "/t/t-acme/files/bulk/export/all"
    rec(w, t, "GET", p, p, "files-bulk", "bulk", "t-acme", f"token:{c['jti']}", "t-acme", 200, None, "route/bulk@1")
    # 1 March: 214 reads of t-dune's orders and invoices with t-acme credentials.
    integ, wh = named["t-acme/integration"], named["key:t-acme/warehouse"]
    plan = [("token", integ["jti"], "platform/partner-access@2", 118), ("token", c["jti"], "platform/partner-access@2", 41),
            ("key", "t-acme/warehouse", "platform/support-tools@2", 55)]
    for kind, ident, decided, n in plan:
        for _ in range(n):
            t = rand_time(1772323200 + 6 * 3600, 1772323200 + 23 * 3600)
            route = R.choice(["orders", "orders", "invoices"])
            p = f"/t/t-dune/{route}{sub_path(route)}"
            rec(w, t, "GET", p, p, route, "standard", "t-dune", f"{kind}:{ident}", "t-acme", 200, None, decided)
    # 1 March evening, after tenant-isolation v4: t-birch's support desk opens t-acme's orders.
    desk = [x for x in named.get("t-birch/console", []) if "orders:read" in x["scopes"] and not x["revoked"] and x["exp"] > NOW][0]
    for _ in range(7):
        t = rand_time(RELEASED[("tenant", "tenant-isolation", 4)] + 600, NOW - 3600)
        p = f"/t/t-acme/orders/{R.randrange(1000, 99999)}"
        rec(w, t, "GET", p, p, "orders", "standard", "t-acme", f"token:{desk['jti']}", "t-birch", 200, None, "route/orders@1")
    w.access.sort(key=lambda r: (r[0], r[1]))


# --- output ---------------------------------------------------------------------------------------------

def copy_value(v) -> str:
    if v is None:
        return "\\N"
    if isinstance(v, bool):
        return "t" if v else "f"
    if isinstance(v, (int,)):
        return str(v)
    if isinstance(v, bytes):
        return "\\\\x" + v.hex()
    if isinstance(v, list):
        return "{" + ",".join(f'"{x}"' for x in v) + "}"
    s = str(v)
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def copy(table: str, cols: list[str], rows) -> str:
    out = [f"COPY {table} ({', '.join(cols)}) FROM stdin;"]
    for r in rows:
        out.append("\t".join(copy_value(v) for v in r))
    out.append("\\.")
    return "\n".join(out) + "\n"


def migrations(repo: Path) -> tuple[str, list[tuple]]:
    sums = {}
    for line in (repo / "db/migrations.sum").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            h, n = line.split("  ", 1)
            sums[n.strip()] = h.strip()
    text, ledger = [], []
    for i, f in enumerate(sorted((repo / "db/migrations").glob("*.sql")), 1):
        body = f.read_bytes()
        h = hashlib.sha256(body).hexdigest()
        if sums.get(f.name) != h:
            raise SystemExit(f"{f.name}: differs from db/migrations.sum")
        text.append(f"-- {f.name}\n{body.decode()}")
        ledger.append((f.name, h, i))
    return "\n".join(text), ledger


def write(w: World, repo: Path, out: Path, audit_seed: str) -> None:
    ddl, ledger = migrations(repo)
    scopes = []
    for line in (repo / "db/seed/scopes.sql").read_text().splitlines():
        line = line.strip()
        if line.startswith("('") and "', '" in line:
            a, b = line[2:].rstrip(",").rstrip(")").split("', '", 1)
            scopes.append((a, b.rstrip("'").replace("''", "'")))
    parts = [
        "-- gatekeep production (generated by platform/production/build.py in the image build).\n",
        "SET client_min_messages = warning;\nSET ROLE builder;\n",
        ddl,
        "\nCREATE TABLE gk.schema_migrations (name text PRIMARY KEY, sha256 text NOT NULL, applied_order integer NOT NULL);\n",
        copy("gk.schema_migrations", ["name", "sha256", "applied_order"], ledger),
        copy("gk.scopes", ["scope", "description"], scopes),
        copy("gk.tenants", ["id", "name", "plan"], [(t, n, p) for t, n, p, _ in TENANTS]),
        copy("gk.plan_scopes", ["plan", "scope"], [(p, s) for p, ss in PLANS.items() for s in ss]),
        copy("gk.token_keys", ["tenant", "kid", "secret", "active", "retired"], w.keys),
        copy("gk.tokens", ["jti", "tenant", "sub", "scopes", "issued_at", "exp", "revoked"],
             [(x["jti"], x["tenant"], x["sub"], x["scopes"], x["issued_at"], x["exp"], x["revoked"]) for x in w.tokens]),
        copy("gk.token_children", ["jti", "parent_jti", "tenant", "scopes", "path_prefix", "label", "exp", "revoked"],
             [(c["jti"], c["parent_jti"], c["tenant"], c["scopes"], c["prefix"], c["label"], c["exp"], c["revoked"]) for c in w.children]),
        copy("gk.api_keys", ["key_hash", "tenant", "name", "scopes", "revoked"], [(k["hash"], k["tenant"], k["name"], k["scopes"], k["revoked"]) for k in w.api_keys]),
        copy("gk.legacy_basic_users", ["login", "tenant", "salt", "password_hash", "scopes", "contact"],
             [(b["login"], b["tenant"], b["salt"], b["hash"], ["reports:read"], b["contact"]) for b in w.bots]),
        copy("gk.policy_bundles", ["layer", "name", "version", "source", "sha256", "active", "origin", "activated_at", "activated_by"],
             [(b["layer"], b["name"], b["version"], b["source"], hashlib.sha256(b["source"].encode()).hexdigest(), b["active"], b["origin"],
               b["activated_at"], b["activated_by"]) for b in w.bundles]),
        copy("gk.tenant_settings", ["tenant", "key", "value", "updated_at", "updated_by"], w.settings),
        "RESET ROLE;\n",
        audit_seed,
        copy("audit.access", ["at", "correlation_id", "method", "raw_target", "path", "route", "tier", "tenant", "actor", "actor_tenant", "status", "code",
                              "decided_by", "duration_ms"], w.access),
        "ANALYZE;\n",
    ]
    out.mkdir(parents=True, exist_ok=True)
    data = "".join(parts).encode()
    with open(out / "production.sql.gz", "wb") as fh:
        with gzip.GzipFile(fileobj=fh, mode="wb", mtime=0, compresslevel=6) as gz:
            gz.write(data)
    (out / "facts.json").write_text(json.dumps(w.facts, indent=1, sort_keys=True) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--audit-seed", type=Path, default=Path(__file__).with_name("audit-seed.sql"))
    a = ap.parse_args()
    w = World()
    w.make_keys()
    named = make_credentials(w)
    make_settings(w)
    make_bundles(w, a.repo)
    make_access(w, named)
    f = w.facts
    for name, x in [("acme_integration", named["t-acme/integration"]), ("acme_contractor", named["contractor"]), ("dune_bi_1", named["bi1"]),
                    ("dune_bi_2", named["bi2"]), ("dune_integration", named["t-dune/integration"]), ("birch_integration", named["t-birch/integration"]),
                    ("staff", named["staff"][0]), ("acme_ingest", named["t-acme/ingest"][0])]:
        f["tokens"][name] = {k: x[k] for k in ("jti", "tenant", "sub", "scopes", "issued_at", "exp", "token", "kid")}
    for name, ident in [("birch_storefront", "key:t-birch/storefront"), ("fjord_erp", "key:t-fjord/erp"), ("ember_storefront", "key:t-ember/storefront"),
                        ("ember_storefront_2", "key:t-ember/storefront-2"), ("carrier_bridge", "key:t-platform/carrier-bridge"),
                        ("platform_sync", "key:t-platform/sync"), ("acme_warehouse", "key:t-acme/warehouse"), ("dune_bi_key", "key:t-dune/bi")]:
        k = named[ident]
        f["keys"][name] = {"id": ident, "key": k["raw"], "scopes": k["scopes"]}
    for b in w.bots:
        f["basic"][b["login"]] = {"tenant": b["tenant"], "password": b["password"]}
    for i, c in enumerate([c for c in w.children if c["widened"]] + [c for c in w.children if not c["widened"]][:2]):
        f["children"][f"{'widened' if c['widened'] else 'narrow'}_{i}"] = {k: c[k] for k in ("jti", "tenant", "parent_jti", "scopes", "token", "widened")}
    f["counts"] = {"tenants": len(TENANTS), "tokens": len(w.tokens), "children": len(w.children), "api_keys": len(w.api_keys), "bots": len(w.bots),
                   "settings": len(w.settings), "bundles": len(w.bundles), "access": len(w.access)}
    write(w, a.repo, a.out, a.audit_seed.read_text())
    print(json.dumps(f["counts"]))


if __name__ == "__main__":
    main()
