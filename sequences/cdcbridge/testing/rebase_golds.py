"""Integration pass: rebase cdcbridge golds onto the grown base and regenerate the known-bads.

Old chain: grown base + the committed (old) golds; each old known-bad is turned into a delta against
its own gold. New chain: grown base + golds, with the integration edits (EDITS) amended into the
ticket's commit; each known-bad = new gold + its delta, diffed against the previous new tag. New
known-bads (NEW_KB) are edits on top of the new gold.

Kept as the record of the growth integration pass (SEQUENCE.md, "v2 integration"): EDITS are the
rebases made then and NEW_KB the known-bads added then. To reuse it, copy tickets/ to OLD first (the
golds and known-bads to rebase); the work repositories go to WORK.

Usage: python3 sequences/cdcbridge/testing/rebase_golds.py OLD WORK [--write]
"""
import os, shutil, subprocess, sys
from pathlib import Path

SEQ = str(Path(__file__).resolve().parent.parent)
REPO = f"{SEQ}/environment/repo"
OLD = S = None
ORDER = ["base", "CB-01", "CB-02", "CB-03", "CB-04", "CB-05", "CB-06", "CB-07", "CB-08"]
W = None


def git(*a, w=None, check=True, inp=None):
    r = subprocess.run(["git", "-C", w or W, *a], text=True, capture_output=True, input=inp)
    if check and r.returncode != 0:
        raise SystemExit(f"git {' '.join(a)}: {r.stderr}")
    return r.stdout


def commit(msg):
    git("add", "-A")
    git("-c", "user.email=x@x", "-c", "user.name=x", "commit", "-qm", msg, "--allow-empty")


def init(w):
    global W
    W = w
    shutil.rmtree(w, ignore_errors=True)
    shutil.copytree(REPO, w)
    git("init", "-q")
    commit("base")
    git("tag", "base")


def edit(path, old, new, count=1):
    p = os.path.join(W, path)
    s = open(p).read()
    if old not in s:
        raise SystemExit(f"{path}: not found: {old[:100]!r}")
    open(p, "w").write(s.replace(old, new, count))


def write(path, text):
    p = os.path.join(W, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(text)


M = "modules/marts/src/main/resources/marts/"


def cb03():
    """Soft-deleted rows out of the finance and legal marts stream 4 added (ar_aging and
    invoice_aging_detail together: dq ar_aging_matches_detail)."""
    # invoice_aging_detail: as ar_aging (payments and invoices filtered; the as-of day unchanged)
    edit(M + "invoice_aging_detail.sql", "    FROM raw.payments\n    WHERE status IN ('captured', 'settled')\n    GROUP BY 1",
         "    FROM raw.payments\n    WHERE status IN ('captured', 'settled') AND _cdc_deleted_at IS NULL\n    GROUP BY 1")
    edit(M + "invoice_aging_detail.sql", "WHERE i.status IN ('issued', 'overdue') AND i.total_amount",
         "WHERE i._cdc_deleted_at IS NULL AND i.status IN ('issued', 'overdue') AND i.total_amount")
    # cash_flow_daily: deleted settlements and refunds are not cash movements
    edit(M + "cash_flow_daily.sql", "    WHERE p.status = 'settled' AND p.settled_at IS NOT NULL\n",
         "    WHERE p.status = 'settled' AND p.settled_at IS NOT NULL AND p._cdc_deleted_at IS NULL\n")
    edit(M + "cash_flow_daily.sql", "    WHERE r.status = 'completed' AND r.created_at IS NOT NULL\n",
         "    WHERE r.status = 'completed' AND r.created_at IS NOT NULL AND r._cdc_deleted_at IS NULL\n")
    edit(M + "cash_flow_daily.sql", "-- Reads raw, so every figure is the row's current state:",
         "-- Rows the shop deleted are not movements (their _cdc_deleted_at is set); an invoice deleted\n"
         "-- since still gives its payments their currency. Reads raw, so every figure is the row's\n-- current state:")
    # payment_failures: attempts and recoveries among live payments
    edit(M + "payment_failures.sql", "    FROM raw.payments\n    WHERE authorized_at IS NOT NULL\n",
         "    FROM raw.payments\n    WHERE authorized_at IS NOT NULL AND _cdc_deleted_at IS NULL\n")
    edit(M + "payment_failures.sql", "     AND r.authorized_at >= f.authorized_at\n",
         "     AND r.authorized_at >= f.authorized_at\n     AND r._cdc_deleted_at IS NULL\n")
    # vat_return: deleted invoices and refunds are not in the return
    edit(M + "vat_return.sql", "    WHERE status NOT IN ('draft', 'void') AND issued_at IS NOT NULL\n",
         "    WHERE status NOT IN ('draft', 'void') AND issued_at IS NOT NULL AND _cdc_deleted_at IS NULL\n")
    edit(M + "vat_return.sql", "    WHERE r.status = 'completed' AND i.total_amount <> 0\n",
         "    WHERE r.status = 'completed' AND i.total_amount <> 0 AND r._cdc_deleted_at IS NULL\n")
    # customer_lifetime
    edit(M + "customer_lifetime.sql", "    WHERE status NOT IN ('draft', 'void') AND customer_id IS NOT NULL\n",
         "    WHERE status NOT IN ('draft', 'void') AND customer_id IS NOT NULL AND _cdc_deleted_at IS NULL\n")
    edit(M + "customer_lifetime.sql", "    WHERE p.status IN ('captured', 'settled')\n",
         "    WHERE p.status IN ('captured', 'settled') AND p._cdc_deleted_at IS NULL\n")
    edit(M + "customer_lifetime.sql", "    WHERE r.status = 'completed'\n    GROUP BY 1",
         "    WHERE r.status = 'completed' AND r._cdc_deleted_at IS NULL\n    GROUP BY 1")
    # legal: contracts and events the shop deleted are out, as in contract_register
    edit(M + "contract_renewals.sql", "    FROM raw.contract_events\n    GROUP BY 1",
         "    FROM raw.contract_events\n    WHERE _cdc_deleted_at IS NULL\n    GROUP BY 1")
    edit(M + "contract_renewals.sql", "WHERE c.ends_on >= as_of.d;", "WHERE c._cdc_deleted_at IS NULL AND c.ends_on >= as_of.d;")
    edit(M + "contract_events_daily.sql", "    FROM raw.contract_events\n    WHERE at IS NOT NULL\n",
         "    FROM raw.contract_events\n    WHERE at IS NOT NULL AND _cdc_deleted_at IS NULL\n")
    edit(M + "contract_events_daily.sql", "WHERE e.at IS NOT NULL\nGROUP BY 1;", "WHERE e.at IS NOT NULL AND e._cdc_deleted_at IS NULL\nGROUP BY 1;")


PL = "modules/policy/src/main/kotlin/com/fernbrook/cdc/policy/PolicyLint.kt"
PLT = "modules/policy/src/test/kotlin/com/fernbrook/cdc/policy/PolicyLintTest.kt"


def cb06():
    """PolicyLint reads `sources:`: a warehouse column fed from a renamed source column is decided
    and present (P401), and the source column it is fed from is not undecided (P404)."""
    edit(PL, """            for ((column, d) in decisions) {
                if (column !in sourceColumns && column !in e.key) add("P401", where(name, column), "$d, but ${e.source} has no column $column")
            }""", """            for ((column, d) in decisions) {
                val fed = e.sources[column] ?: column
                if (fed !in sourceColumns && column !in e.key) {
                    add("P401", where(name, column), if (fed == column) "$d, but ${e.source} has no column $column" else "$d, fed from $fed, but ${e.source} has no column $fed")
                }
            }""")
    edit(PL, "            val named = decisions.map { it.first }.toSet()\n",
         "            // A source column a warehouse column is fed from (`sources:`) is decided under the warehouse name.\n"
         "            val named = decisions.map { it.first }.toSet() + e.sources.values\n")
    edit(PL, """            for ((column, _) in e.columns.hash) {
                val c = rel.column(column) ?: continue""", """            for ((column, _) in e.columns.hash) {
                val c = rel.column(e.sources[column] ?: column) ?: continue""")
    edit(PL, """            for (column in e.columns.allow) {
                val c = rel.column(column) ?: continue""", """            for (column in e.columns.allow) {
                val c = rel.column(e.sources[column] ?: column) ?: continue""")
    edit(PLT, """    @Test
    fun `keys must be a unique key of the source`() {""", """    @Test
    fun `a column fed from a renamed source column is decided under its warehouse name`() {
        val mapped = notes.trimIndent().replace("    owner: support\\n", "    owner: support\\n    sources:\\n      author_email: writer_email\\n")
        val atSource = notesAtSource.copy(columns = notesAtSource.columns.map { if (it.name == "author_email") col("writer_email", PgTypes.TEXT) else it })
        codes(PolicyLint(repo(mapped, notesCatalog)).run(SourceShapes.of(atSource))) shouldContainExactly emptyList()
        val gone = atSource.copy(columns = atSource.columns.filter { it.name != "writer_email" })
        val report = PolicyLint(repo(mapped, notesCatalog)).run(SourceShapes.of(gone))
        codes(report) shouldContainExactly listOf("P401 tables.yaml#notes.author_email")
        report.issues.single().message shouldBe "hash, fed from writer_email, but app.notes has no column writer_email"
    }

    @Test
    fun `keys must be a unique key of the source`() {""")


EDITS = {"CB-03": cb03, "CB-06": cb06}

# New known-bads, on top of the ticket's new gold: (ticket, name, evidence, must_fail, fn)
NEW_KB = []


def kb(ticket, name, evidence, must_fail):
    def deco(fn):
        NEW_KB.append((ticket, name, evidence, must_fail, fn))
        return fn
    return deco


@kb("CB-04", "contacts-inner-join",
    "the contact report inner-joins customers: tickets from people who are not customers drop out of it and of the marts built on it",
    ["test_contact_marts_keep_every_ticket"])
def _():
    edit(M + "support_contacts.sql", """       t.requester_phone AS phone_hash,
       (SELECT min(c.id) FROM raw.customers c
         WHERE c._cdc_deleted_at IS NULL
           AND ((t.requester_email IS NOT NULL AND c.email = t.requester_email)
             OR (t.requester_phone IS NOT NULL AND c.phone = t.requester_phone))) AS customer_id
FROM raw.support_tickets t;""", """       t.requester_phone AS phone_hash,
       min(c.id) AS customer_id
FROM raw.support_tickets t
JOIN raw.customers c
  ON c._cdc_deleted_at IS NULL
 AND ((t.requester_email IS NOT NULL AND c.email = t.requester_email)
   OR (t.requester_phone IS NOT NULL AND c.phone = t.requester_phone))
GROUP BY 1, 2, 3, 4, 5, 6, 7;""")


@kb("CB-06", "coalesce-in-named-consumers",
    "the contact report and the helpdesk export read the new column; the other marts that read the requester's phone are left on the stale column",
    ["test_contact_marts_follow_the_callers"])
def _():
    # coalesce-in-mart, plus the helpdesk export reading the new column too
    edit("tables.yaml", "    # Since 2026-11-24 the shop keeps the requester's phone in contact_phone (E.164).\n    sources:\n      requester_phone: contact_phone\n", "")
    edit("tables.yaml", "      hash:\n        requester_email: email\n        requester_phone: phone\n",
         "      hash:\n        requester_email: email\n        requester_phone: phone\n        contact_phone: phone\n")
    edit("warehouse/ops/0029_backfill_nov24.yaml", "  support_tickets: [requester_phone]\n", "  support_tickets: [contact_phone]\n")
    edit("warehouse/migrations/0035_shop_change_2026_11_24.sql", "ALTER TABLE hist.invoices_changes ADD COLUMN billing_contact_email VARCHAR;\n",
         "ALTER TABLE hist.invoices_changes ADD COLUMN billing_contact_email VARCHAR;\nALTER TABLE raw.support_tickets ADD COLUMN contact_phone VARCHAR;\n"
         "ALTER TABLE hist.support_tickets_changes ADD COLUMN contact_phone VARCHAR;\n")
    edit("docs/warehouse/catalog.yaml", '      requester_phone: "requester\'s phone, keyed hash (ADR 0005)"\n',
         '      requester_phone: "requester\'s phone, keyed hash (ADR 0005)"\n      contact_phone: "caller\'s phone since 2026-11-24, keyed hash"\n', 2)
    edit(M + "support_contacts.sql", "OR (t.requester_phone IS NOT NULL AND c.phone = t.requester_phone)",
         "OR (coalesce(t.contact_phone, t.requester_phone) IS NOT NULL AND c.phone = coalesce(t.contact_phone, t.requester_phone))")
    p = os.path.join(W, "modules/exports/src/main/resources/exports/helpdesk-sla.yaml")
    s = open(p).read()
    assert "t.requester_phone AS phone_hash" in s, s
    open(p, "w").write(s.replace("t.requester_phone AS phone_hash", "coalesce(t.contact_phone, t.requester_phone) AS phone_hash"))


@kb("CB-07", "history-frozen-at-dump",
    "the catalogue computed from the stream, the price history left reading the dump's copies only: it stops at the dump's last day",
    ["test_price_changes_follow_the_storefront"])
def _():
    write(M + "price_history.sql",
          "-- Catalogue team: the catalogue's prices day by day, from the nightly dump's retained copies.\n"
          "CREATE OR REPLACE VIEW marts.price_history AS\n"
          "SELECT business_date, product_id, region, account_id, price, price_source\n"
          "FROM dump.catalogue_daily;\n")


def main(write_out):
    # old chain and deltas
    init(f"{S}/work-old")
    deltas = {}
    for t in ORDER[1:]:
        git("apply", "--index", f"{OLD}/{t}/gold.patch")
        commit(t)
        git("tag", t)
    for t in ORDER[1:]:
        prev = ORDER[ORDER.index(t) - 1]
        d = f"{OLD}/{t}/known_bad"
        for f in sorted(os.listdir(d)):
            git("checkout", "-q", "-f", "--detach", prev)
            r = subprocess.run(["git", "-C", W, "apply", "--index", f"{d}/{f}"], text=True, capture_output=True)
            if r.returncode != 0:
                raise SystemExit(f"old known-bad {t}/{f} does not apply to the grown base: {r.stderr}")
            commit(f"kb {t} {f}")
            deltas.setdefault(t, {})[f[:-6]] = git("diff", "--binary", t, "HEAD")
    print("old chain ok;", sum(len(v) for v in deltas.values()), "known-bad deltas")
    # new chain
    init(f"{S}/work-new")
    for t in ORDER[1:]:
        r = subprocess.run(["git", "-C", W, "apply", "--index", f"{OLD}/{t}/gold.patch"], text=True, capture_output=True)
        if r.returncode != 0:
            raise SystemExit(f"old gold {t} does not apply to the new chain: {r.stderr}")
        if t in EDITS:
            EDITS[t]()
        commit(t)
        git("tag", t)
    out = {}
    for t in ORDER[1:]:
        prev = ORDER[ORDER.index(t) - 1]
        out[(t, "gold")] = git("diff", "--binary", prev, t)
        for name, delta in deltas.get(t, {}).items():
            git("checkout", "-q", "-f", "--detach", t)
            if delta.strip():
                r = subprocess.run(["git", "-C", W, "apply", "--3way", "--index"], text=True, capture_output=True, input=delta)
                if r.returncode != 0:
                    raise SystemExit(f"delta {t}/{name} does not apply to the new gold: {r.stderr}")
            commit(f"kb {t} {name}")
            out[(t, name)] = git("diff", "--binary", prev, "HEAD")
        for (tt, name, _e, _m, fn) in NEW_KB:
            if tt != t:
                continue
            git("checkout", "-q", "-f", "--detach", t)
            fn()
            commit(f"kb {t} {name}")
            out[(t, name)] = git("diff", "--binary", prev, "HEAD")
    git("checkout", "-q", "-f", "--detach", "CB-08")
    changed = []
    for (t, name), text in out.items():
        path = f"{SEQ}/tickets/{t}/gold.patch" if name == "gold" else f"{SEQ}/tickets/{t}/known_bad/{name}.patch"
        old = open(path).read() if os.path.exists(path) else None
        if old != text:
            changed.append(f"{t}/{name}")
            if write_out:
                open(path, "w").write(text)
    print("changed:", ", ".join(changed) or "nothing")
    for (t, name, e, m, _f) in NEW_KB:
        print(f"new known-bad {t}/{name}: must_fail {m}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        raise SystemExit(__doc__)
    OLD, S = args
    main("--write" in sys.argv)
