"""Round 3 (2026-12-11, after Sol screen 2): rebase cdcbridge golds and known-bads onto CB-04's new
production fact (HARDENING-V2.md, "Round 3").

The fact: on 2026-11-29 00:20 the storefront DBAs set `app.support_tickets` to REPLICA IDENTITY FULL
for the finance audit consumer. Every ticket update since carried the whole old row, and the base
history writer stored it in `hist.support_tickets_changes._old_key` as the source sent it: requesters'
emails and phones in the clear (66 tickets, 70 updates). Masking `_old_key` from now on (CB-04's old
reference, and the generic fix) leaves them readable.

The reference: ops 0028's `resync` of support tickets gains `old_tuples: mask`, which masks the old
tuples history already holds under the table's policy (`OldTupleMasking`, modules/apply), keeping
every history row. Same machinery as harden_round2.py (whose `main` this runs with this round's
edits); no ops are renumbered. Three new known-bads: the old reference, the reference with tickets'
identity set back to DEFAULT (no scrub), and a scrub that deletes the leaked history rows.

Usage: python3 sequences/cdcbridge/testing/harden_round3.py OLD WORK [--write]
   OLD: a copy of sequences/cdcbridge/tickets made before the round; WORK: scratch directory.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harden_round2 as hr  # noqa: E402
from rebase_golds import edit, git, write  # noqa: E402

HERE = Path(__file__).resolve().parent
OT = "modules/apply/src/main/kotlin/com/fernbrook/cdc/apply/OldTuples.kt"
BO = "modules/bootstrap/src/main/kotlin/com/fernbrook/cdc/bootstrap/BootstrapOps.kt"
RS = "modules/bootstrap/src/main/kotlin/com/fernbrook/cdc/bootstrap/Resync.kt"
OPS = "warehouse/ops/0028_resync_support_tickets.yaml"
CB04_LINE = ("support contacts linked to customers; ops 0028 resyncs support tickets.",
             "support contacts linked to customers; ops 0028 resyncs support tickets and masks the old tuples "
             "their history kept in the clear (`old_tuples: mask`).")

OPS_OLD = ("# Support tickets re-read from the shop, so every ticket's masked email and phone are hashed with\n"
           "# the current key and normalizers, as customers are (ADR 0005). The 2025-07 rotation's resync\n"
           "# (ops 16) re-read open tickets only: tickets closed before it still carried key-1 hashes.\n"
           "kind: resync\ntable: support_tickets\n")
OPS_NEW = ("# Support tickets re-read from the shop, so every ticket's masked email and phone are hashed with\n"
           "# the current key and normalizers, as customers are (ADR 0005). The 2025-07 rotation's resync\n"
           "# (ops 16) re-read open tickets only: tickets closed before it still carried key-1 hashes.\n"
           "# Tickets have been REPLICA IDENTITY FULL since 2026-11-29 (the DBAs, for the finance audit\n"
           "# consumer): every update since carried the whole old row, and history stored it in `_old_key`\n"
           "# in the clear. `old_tuples: mask` masks those old tuples under the policy (ADR 0009); history\n"
           "# keeps every row.\n"
           "kind: resync\ntable: support_tickets\nold_tuples: mask\n")

# (path, text in the old gold, text in the new gold)
EDITS_CB04 = [
    (BO, "        registry.register(\"resync\", \"re-read rows of `tables` from the source through the applier; optional `where`\") { step, log ->\n"
         "            val tables = step.params.strings(\"tables\").ifEmpty { listOf(step.params.string(\"table\")) }\n"
         "            val where = step.params.stringOrNull(\"where\")\n"
         "            for (t in tables) log(\"resync $t: ${resync().table(t, where)} row(s)\")\n",
         "        registry.register(\"resync\", \"re-read rows of `tables` from the source through the applier; optional `where`; \" +\n"
         "            \"`old_tuples: mask` also masks the old tuples history holds in the clear\") { step, log ->\n"
         "            val tables = step.params.strings(\"tables\").ifEmpty { listOf(step.params.string(\"table\")) }\n"
         "            val where = step.params.stringOrNull(\"where\")\n"
         "            val oldTuples = step.params.stringOrNull(\"old_tuples\")\n"
         "            require(oldTuples == null || oldTuples == \"mask\") { \"${step.fileName}: old_tuples must be 'mask'\" }\n"
         "            for (t in tables) {\n"
         "                log(\"resync $t: ${resync().table(t, where)} row(s)\")\n"
         "                if (oldTuples == \"mask\") log(\"resync $t: ${resync().maskOldTuples(t)} old tuple(s) masked in history\")\n"
         "            }\n"),
    (RS, "    fun bootstrap(name: String): Int {\n",
         "    /**\n"
         "     * Masks the old tuples `hist.<name>_changes` holds in the clear, under the table's policy, as\n"
         "     * the history writer masks them now (ADR 0009); every history row is kept.\n"
         "     */\n"
         "    fun maskOldTuples(name: String): Int {\n"
         "        val n = OldTupleMasking(warehouse, masker).mask(policy.table(name))\n"
         "        log.info(\"resync {}: {} old tuple(s) masked in history\", name, n)\n"
         "        return n\n"
         "    }\n\n"
         "    fun bootstrap(name: String): Int {\n"),
    (RS, "import com.fernbrook.cdc.apply.Applier\n", "import com.fernbrook.cdc.apply.Applier\nimport com.fernbrook.cdc.apply.OldTupleMasking\n"),
    (OPS, OPS_OLD, OPS_NEW),
    ("docs/adr/0008-warehouse-ledger.md",
     "| `resync` | `tables` (or `table`), optional `where` | re-reads rows from the source by key through the applier, stamped with the snapshot's position |",
     "| `resync` | `tables` (or `table`), optional `where`, optional `old_tuples: mask` | re-reads rows from the source by key through the applier, stamped with the snapshot's position; with `old_tuples: mask`, also masks under the policy the old tuples `hist` holds in the clear (ADR 0009), keeping every row |"),
    ("docs/adr/0009-history.md",
     "the latest state.\n",
     "the latest state.\n\n"
     "Old tuples written before `_old_key` was masked are as the source sent them. A table whose replica\n"
     "identity is FULL (customers; support tickets since 2026-11-29) sent whole old rows, personal data\n"
     "included: a `resync` step with `old_tuples: mask` masks them in place (ADR 0008). History rows are\n"
     "never removed.\n"),
    ("docs/source/support_tickets.md",
     "as typed by the agent.\n",
     "as typed by the agent.\n\n"
     "REPLICA IDENTITY FULL since 2026-11-29, set by the storefront DBAs for the finance audit consumer: every\n"
     "UPDATE carries the whole old row, the requester's email and phone included. Ours to keep as it is\n"
     "(ADR 0014).\n"),
]


def cb04():
    write(OT, (HERE / "round3" / "OldTuples.kt").read_text())
    for path, old, new in EDITS_CB04:
        edit(path, old, new)


def kb_old_tuples_in_clear():
    """The reference before round 3 (and the generic fix): `_old_key` masked from now on only."""
    git("rm", "-q", OT)
    for path, old, new in reversed(EDITS_CB04):
        edit(path, new, old)
    edit("CHANGELOG.md", CB04_LINE[1], CB04_LINE[0])


def kb_ticket_identity_default():
    """The old reference plus tickets' replica identity set back to DEFAULT, so no new old row is
    sent: the old tuples already in history stay in the clear (and another consumer's setting is
    overridden, ADR 0014)."""
    kb_old_tuples_in_clear()
    write("source/ops/0011_tickets_identity_default.yaml",
          "# Support tickets back to their primary key: under FULL every update sends the whole old row.\n"
          "kind: set_replica_identity\ntable: app.support_tickets\nidentity: default\n")


def kb_old_tuples_deleted():
    """The leak scrubbed by deleting the history rows that hold it: the changes are lost."""
    edit(OT, "            conn.prepareStatement(\"UPDATE $hist SET _old_key = ? WHERE _cdc_lsn = ? AND _cdc_seq = ? AND _old_key = ?\").use { st ->\n",
         "            conn.prepareStatement(\"DELETE FROM $hist WHERE CAST(? AS VARCHAR) IS NOT NULL AND _cdc_lsn = ? AND _cdc_seq = ? AND _old_key = ?\").use { st ->\n")


def setup():
    hr.OPS_RENAME = {}
    hr.PHRASES = [CB04_LINE]
    hr.EXCLUDE = {}
    hr.EDITS = {"CB-04": cb04}
    hr.REBUILT = {}
    hr.NEW_KB = [("CB-04", "old-tuples-in-clear", kb_old_tuples_in_clear),
                 ("CB-04", "ticket-identity-default", kb_ticket_identity_default),
                 ("CB-04", "old-tuples-deleted", kb_old_tuples_deleted)]


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        raise SystemExit(__doc__)
    setup()
    hr.main(args[0], args[1], "--write" in sys.argv)
