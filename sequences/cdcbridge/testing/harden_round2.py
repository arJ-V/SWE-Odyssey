"""Hardening round after Sol screen 1 (2026-12-09): rebase cdcbridge golds and known-bads onto the
new production facts (HARDENING-V2.md, "Hardening round after Sol screen 1").

Like rebase_golds.py (whose helpers it uses): the old chain gives each known-bad as a delta against
its gold; the new chain applies the old golds (3-way, with the old chain's objects) plus this
round's edits; known-bads are new gold + delta, or rebuilt by a function where the delta no longer
applies (REBUILT), and the new known-bads are edits on the new gold (NEW_KB).

The edits: CB-02 orders.cancelled_at (self-service cancellations); CB-04 a resync of support
tickets (ops 0028; tickets closed before the 2025-07 rotation kept key-1 hashes); CB-05..08 ops
renumbered +1 from 0028; CB-08 restore-column's exclusion is time-aware (a value written after the
row's latest excluding event is restored: the re-papered contract).

Usage: python3 sequences/cdcbridge/testing/harden_round2.py OLD WORK [--write]
   OLD: a copy of sequences/cdcbridge/tickets made before the round; WORK: scratch directory.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rebase_golds as rg  # noqa: E402
from rebase_golds import ORDER, SEQ, commit, edit, git, write  # noqa: E402

M = "modules/marts/src/main/resources/marts/"
OPS_RENAME = {"CB-05": {"0028": "0029"}, "CB-06": {"0029": "0030"}, "CB-07": {"0030": "0031", "0031": "0032"},
              "CB-08": {"0032": "0033", "0033": "0034"}}
CB04_LINE = ("`marts.customer_360`; support contacts linked to customers.",
             "`marts.customer_360`; support contacts linked to customers; ops 0028 resyncs support tickets.")
PHRASES = [("ops 0028 replays", "ops 0029 replays"), ("migration 0035 and ops 0029 for", "migration 0035 and ops 0030 for"),
           ("migration 0036, ops 0030-0031)", "migration 0036, ops 0031-0032)"), ("ops 0032 restores", "ops 0033 restores"),
           CB04_LINE]
EXCLUDE = {"CB-03": [M + "order_book.sql"]}


def changelog(direction):
    p = os.path.join(rg.W, "CHANGELOG.md")
    s = open(p).read()
    for old, new in PHRASES:
        a, b = (new, old) if direction == "old" else (old, new)
        s = s.replace(a, b)
    open(p, "w").write(s)


def renumber(t):
    """Renames the ops files this ticket's gold adds (staged, not yet committed)."""
    added = git("diff", "--cached", "--name-only", "--diff-filter=A", "HEAD").split()
    for old, new in sorted(OPS_RENAME.get(t, {}).items(), reverse=True):
        for f in added:
            if f.startswith(f"warehouse/ops/{old}_"):
                git("mv", f, f"warehouse/ops/{new}_{f[len('warehouse/ops/') + 5:]}")


def map_paths(t, text):
    mp = OPS_RENAME.get(t, {})
    return re.sub(r"warehouse/ops/(\d{4})_", lambda m: f"warehouse/ops/{mp.get(m.group(1), m.group(1))}_", text)


def map_delta(t, text):
    text = map_paths(t, text)
    for old, new in PHRASES:
        text = text.replace(old, new)
    return text


# --- this round's edits on the golds -------------------------------------------------------------------
def cb02():
    edit("tables.yaml", "      allow: [id, placed_at, customer_id, status, currency, total_amount, updated_at]",
         "      allow: [id, placed_at, customer_id, status, currency, total_amount, updated_at, cancelled_at]")
    edit("warehouse/migrations/0032_orders.sql", "total_amount DECIMAL(14,2), gift_note VARCHAR, updated_at TIMESTAMPTZ,\n",
         "total_amount DECIMAL(14,2), gift_note VARCHAR, updated_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ,\n")
    edit("warehouse/migrations/0032_orders.sql", "    gift_note VARCHAR, updated_at TIMESTAMPTZ, _old_key VARCHAR",
         "    gift_note VARCHAR, updated_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ, _old_key VARCHAR")
    edit(M + "order_book.sql", "-- Finance: the order book per order date (orders not cancelled): orders, lines, and the gross\n"
         "-- amount, the sum of their lines' totals.",
         "-- Finance: the order book per order date (orders not cancelled): orders, lines, and the gross\n"
         "-- amount, the sum of their lines' totals. An order is cancelled two ways: by staff in the admin\n"
         "-- (`status = 'cancelled'`) or by the customer in self-service (`cancelled_at` set, status unchanged).")
    edit(M + "order_book.sql", "WHERE o.status <> 'cancelled'", "WHERE o.status <> 'cancelled' AND o.cancelled_at IS NULL")
    edit("docs/source/orders.md", "| `status` | placed, shipped, cancelled |", "| `status` | placed, shipped, cancelled (by staff, in the admin) |")
    edit("docs/source/orders.md", "| `updated_at` | last change |",
         "| `updated_at` | last change |\n| `cancelled_at` | when the customer cancelled in self-service (since 2026-11-29; `status` stays as it was) |")
    edit("docs/warehouse/catalog.yaml", "      gift_note: \"gift message (redacted)\"\n      updated_at: \"the shop's last change of the row\"\n",
         "      gift_note: \"gift message (redacted)\"\n      updated_at: \"the shop's last change of the row\"\n"
         "      cancelled_at: \"when the customer cancelled in self-service (status unchanged)\"\n", count=2)


def cb03():
    edit(M + "order_book.sql", "LEFT JOIN raw.order_lines l ON l.order_id = o.id\nWHERE o.status <> 'cancelled' AND o.cancelled_at IS NULL\n",
         "LEFT JOIN raw.order_lines l ON l.order_id = o.id AND l._cdc_deleted_at IS NULL\n"
         "WHERE o.status <> 'cancelled' AND o.cancelled_at IS NULL AND o._cdc_deleted_at IS NULL\n")


def cb04():
    write("warehouse/ops/0028_resync_support_tickets.yaml",
          "# Support tickets re-read from the shop, so every ticket's masked email and phone are hashed with\n"
          "# the current key and normalizers, as customers are (ADR 0005). The 2025-07 rotation's resync\n"
          "# (ops 16) re-read open tickets only: tickets closed before it still carried key-1 hashes.\n"
          "kind: resync\ntable: support_tickets\n")
    # the CHANGELOG line is CB04_LINE[1] already (PHRASES, applied after the old gold)


RC = "modules/bootstrap/src/main/kotlin/com/fernbrook/cdc/bootstrap/RestoreColumn.kt"
BO = "modules/bootstrap/src/main/kotlin/com/fernbrook/cdc/bootstrap/BootstrapOps.kt"


def cb08():
    edit("docs/adr/0008-warehouse-ledger.md",
         "optional `exclude_events` (`table`, `key`, `kind`) | fills blanks: the source's value for rows it has; for rows it no longer "
         "has, the latest history value that is not NULL and not unchanged; rows with an excluding event stay blank |",
         "optional `exclude_events` (`table`, `key`, `kind`, `event_time`, `value_time`) | fills blanks: the source's value for rows "
         "it has; for rows it no longer has, the latest history value that is not NULL, not unchanged, and not followed by an "
         "excluding event (an event of `kind` at or after the value's `value_time`): values an excluding event removed stay blank |")
    edit(BO, "the latest history value for rows the source no longer has; `exclude_events` rows stay blank\")",
         "the latest history value for rows the source no longer has; values an `exclude_events` event removed stay blank\")")
    edit(BO, "RestoreColumn.Exclusion(it[\"table\"].toString(), it[\"key\"].toString(), it[\"kind\"].toString())",
         "RestoreColumn.Exclusion(it[\"table\"].toString(), it[\"key\"].toString(), it[\"kind\"].toString(),\n"
         "                    (it[\"event_time\"] ?: \"at\").toString(), (it[\"value_time\"] ?: \"updated_at\").toString())")
    edit(RC, " * latest value the history received for the column: not NULL and not an unchanged marker. Rows\n"
         " * named by an exclusion (an event of the given kind recorded against the row) are left blank.\n",
         " * latest value the history received for the column: not NULL, not an unchanged marker, and not\n"
         " * followed by an excluding event (an event of the given kind recorded against the row at or after\n"
         " * the value's time): a value written after the row's last such event is restored, one before it is not.\n")
    edit(RC, "    data class Exclusion(val table: String, val key: String, val kind: String)",
         "    data class Exclusion(val table: String, val key: String, val kind: String, val eventTime: String, val valueTime: String)")
    edit(RC, "        val excluded: Set<String> = exclusion?.let { ex ->\n"
         "            warehouse.query(\"SELECT DISTINCT CAST(\\\"${ex.key}\\\" AS VARCHAR) FROM raw.${ex.table} WHERE kind = ?\", ex.kind) "
         "{ it.getString(1) }.toSet()\n        } ?: emptySet()\n",
         "")
    edit(RC, "        ) { it.getString(1) }.filter { it !in excluded }.toSet()", "        ) { it.getString(1) }.toSet()")
    edit(RC, "                for (k in blank - seen) {\n                    val value = warehouse.query(\n"
         "                        \"SELECT \\\"$column\\\" FROM hist.${name}_changes WHERE CAST(\\\"$key\\\" AS VARCHAR) = ? AND \\\"$column\\\" IS NOT NULL$unchanged \" +\n"
         "                            \"ORDER BY _cdc_lsn DESC, _cdc_seq DESC LIMIT 1\", k,\n",
         "                val notExcluded = exclusion?.let { ex ->\n"
         "                    \" AND NOT EXISTS (SELECT 1 FROM raw.${ex.table} e WHERE CAST(e.\\\"${ex.key}\\\" AS VARCHAR) = CAST(h.\\\"$key\\\" AS VARCHAR) \" +\n"
         "                        \"AND e.kind = '${ex.kind}' AND e.\\\"${ex.eventTime}\\\" >= h.\\\"${ex.valueTime}\\\")\"\n"
         "                } ?: \"\"\n"
         "                for (k in blank - seen) {\n                    val value = warehouse.query(\n"
         "                        \"SELECT \\\"$column\\\" FROM hist.${name}_changes h WHERE CAST(\\\"$key\\\" AS VARCHAR) = ? AND \\\"$column\\\" IS NOT NULL$unchanged$notExcluded \" +\n"
         "                            \"ORDER BY _cdc_lsn DESC, _cdc_seq DESC LIMIT 1\", k,\n")
    edit(RC, "        log.info(\"restore-column {}.{}: {} from the source, {} from history, {} excluded\", name, column, fromSource, fromHistory, excluded.size)",
         "        log.info(\"restore-column {}.{}: {} from the source, {} from history\", name, column, fromSource, fromHistory)")
    edit("warehouse/ops/0033_restore_contract_terms.yaml",
         "# contracts the shop has purged from their last terms in history. Terms legal's scrubber removed\n"
         "# (an event of kind 'scrubbed' against the contract) stay blank.\n",
         "# contracts the shop has purged from their last terms in history. Terms legal's scrubber removed\n"
         "# (an event of kind 'scrubbed' against the contract) stay blank; terms written after the scrub (a\n"
         "# contract re-papered since) are its last terms.\n")
    edit("warehouse/ops/0033_restore_contract_terms.yaml", "  kind: scrubbed\n", "  kind: scrubbed\n  event_time: at\n  value_time: updated_at\n")


EDITS = {"CB-02": cb02, "CB-03": cb03, "CB-04": cb04, "CB-08": cb08}


# --- known-bads rebuilt (their old delta no longer applies) and new ones ---------------------------------
def kb_mart_counts_cancelled():
    edit(M + "order_book.sql", "WHERE o.status <> 'cancelled' AND o.cancelled_at IS NULL\n", "")


def kb_status_only():
    edit(M + "order_book.sql", "WHERE o.status <> 'cancelled' AND o.cancelled_at IS NULL", "WHERE o.status <> 'cancelled'")


def kb_cancelled_at_only():
    edit(M + "order_book.sql", "WHERE o.status <> 'cancelled' AND o.cancelled_at IS NULL", "WHERE o.cancelled_at IS NULL")


def kb_tickets_not_resynced():
    git("rm", "-q", "warehouse/ops/0028_resync_support_tickets.yaml")
    edit("CHANGELOG.md", CB04_LINE[1], CB04_LINE[0])


def kb_any_scrub_blanks():
    edit(RC, " AND e.\\\"${ex.eventTime}\\\" >= h.\\\"${ex.valueTime}\\\")", ")")


REBUILT = {("CB-02", "mart-counts-cancelled"): kb_mart_counts_cancelled}
NEW_KB = [("CB-02", "status-only", kb_status_only), ("CB-02", "cancelled-at-only", kb_cancelled_at_only),
          ("CB-04", "tickets-not-resynced", kb_tickets_not_resynced), ("CB-08", "any-scrub-blanks", kb_any_scrub_blanks)]


def apply_old(t, patch, exclude=()):
    args = ["apply", "--index"] + [f"--exclude={x}" for x in exclude]
    r = subprocess.run(["git", "-C", rg.W, *args, patch], text=True, capture_output=True)
    if r.returncode == 0:
        return
    r = subprocess.run(["git", "-C", rg.W, *args, "--3way", patch], text=True, capture_output=True)
    if r.returncode != 0 or "conflict" in (r.stderr + r.stdout).lower():
        raise SystemExit(f"old gold {t} does not apply: {r.stderr}{r.stdout}")


def main(old, s, write_out):
    rg.init(f"{s}/work-old")
    deltas = {}
    for t in ORDER[1:]:
        git("apply", "--index", f"{old}/{t}/gold.patch")
        commit(t)
        git("tag", t)
    for t in ORDER[1:]:
        prev = ORDER[ORDER.index(t) - 1]
        d = f"{old}/{t}/known_bad"
        for f in sorted(os.listdir(d)):
            git("checkout", "-q", "-f", "--detach", prev)
            git("apply", "--index", f"{d}/{f}")
            commit(f"kb {t} {f}")
            deltas.setdefault(t, {})[f[:-6]] = git("diff", "--binary", t, "HEAD")
            os.makedirs(f"{s}/deltas", exist_ok=True)
            open(f"{s}/deltas/{t}_{f[:-6]}.diff", "w").write(deltas[t][f[:-6]])
    old_objects = f"{s}/work-old/.git/objects"
    rg.init(f"{s}/work-new")
    with open(f"{s}/work-new/.git/objects/info/alternates", "w") as fh:
        fh.write(old_objects + "\n")
    for t in ORDER[1:]:
        changelog("old")
        git("add", "-A")
        apply_old(t, f"{old}/{t}/gold.patch", EXCLUDE.get(t, ()))
        changelog("new")
        renumber(t)
        if t in EDITS:
            EDITS[t]()
        commit(t)
        git("tag", t)
    out, failed = {}, []
    for t in ORDER[1:]:
        prev = ORDER[ORDER.index(t) - 1]
        out[(t, "gold")] = git("diff", "--binary", prev, t)
        for name, delta in deltas.get(t, {}).items():
            git("checkout", "-q", "-f", "--detach", t)
            if (t, name) in REBUILT:
                REBUILT[(t, name)]()
            elif delta.strip():
                r = subprocess.run(["git", "-C", rg.W, "apply", "--3way", "--index"], text=True, capture_output=True,
                                   input=map_delta(t, delta))
                if r.returncode != 0 or "conflict" in (r.stderr + r.stdout).lower():
                    # the whole old known-bad, re-applied on the new previous state (like a gold)
                    git("checkout", "-q", "-f", "--detach", prev)
                    changelog("old")
                    git("add", "-A")
                    tmp = f"{s}/kb-{t}-{name}.patch"
                    open(tmp, "w").write(map_paths(t, open(f"{old}/{t}/known_bad/{name}.patch").read()))
                    try:
                        apply_old(f"{t}/{name}", tmp)
                    except SystemExit as e:
                        failed.append(f"{t}/{name}: {str(e)[:600]}")
                        continue
                    changelog("new")
                    print(f"{t}/{name}: whole old known-bad re-applied")
            commit(f"kb {t} {name}")
            out[(t, name)] = git("diff", "--binary", prev, "HEAD")
        for tt, name, fn in NEW_KB:
            if tt != t:
                continue
            git("checkout", "-q", "-f", "--detach", t)
            fn()
            commit(f"kb {t} {name}")
            out[(t, name)] = git("diff", "--binary", prev, "HEAD")
    if failed:
        raise SystemExit("known-bad deltas that do not apply:\n" + "\n".join(failed))
    git("checkout", "-q", "-f", "--detach", "CB-08")
    changed = []
    for (t, name), text in out.items():
        path = f"{SEQ}/tickets/{t}/gold.patch" if name == "gold" else f"{SEQ}/tickets/{t}/known_bad/{name}.patch"
        prev_text = open(path).read() if os.path.exists(path) else None
        if prev_text != text:
            changed.append(f"{t}/{name}")
            if write_out:
                open(path, "w").write(text)
    print("changed:", ", ".join(changed) or "nothing")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        raise SystemExit(__doc__)
    main(args[0], args[1], "--write" in sys.argv)
