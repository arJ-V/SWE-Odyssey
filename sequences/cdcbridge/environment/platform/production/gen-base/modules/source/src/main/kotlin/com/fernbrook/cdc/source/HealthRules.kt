package com.fernbrook.cdc.source

import com.fernbrook.cdc.policy.Severity

/** One finding of `cdcctl source health`: its rule, what it is about (a slot, a table, a setting), and what. */
data class HealthFinding(val code: String, val severity: Severity, val subject: String, val message: String) {
    fun render(): String = "${severity.label.padEnd(7)} $code  $subject: $message"
}

/**
 * The rules of `cdcctl source health`, with what each checks and why, so the report can stay one
 * line per finding and `cdcctl source health --explain CODE` can say the rest. The same shape as
 * the policy lint's rules (`LintRules`). Codes are stable; a retired rule keeps its code unused.
 *
 * - `S1xx`: the server's replication settings
 * - `S2xx`: replication slots, the bridge's and everyone else's (read, never touched)
 * - `S3xx`: the bridge's publication against tables.yaml (ADR 0004, 0007)
 * - `S4xx`: replica identities of the tables the bridge reads or names (ADR 0014)
 * - `S5xx`: activity at the source that holds decoding back
 *
 * Every rule reads the source's catalogs and statistics views as the bridge's role sees them. None
 * reads a slot's changes or moves a slot; `cdcctl source peek` is the tool that decodes a slot.
 */
object HealthRules {
    data class Rule(val code: String, val severity: Severity, val title: String, val why: String, val reference: String)

    val all: List<Rule> = listOf(
        Rule("S101", Severity.ERROR, "wal_level is not logical",
            "Logical decoding, and so every logical slot and the bridge's stream, needs wal_level = logical. Changing it needs a server restart.",
            "PostgreSQL: wal_level"),
        Rule("S102", Severity.WARNING, "replication slots nearly all in use",
            "Every rehearsal creates a slot of its own (ADR 0011), and a new consumer needs one; at max_replication_slots, creating one fails.",
            "ADR 0011"),
        Rule("S103", Severity.WARNING, "WAL senders nearly all in use",
            "Each streaming connection (the bridge's, a rehearsal's, a standby's, another consumer's) takes one of max_wal_senders; past it, a new stream is refused.",
            "PostgreSQL: max_wal_senders"),
        Rule("S104", Severity.NOTE, "slot WAL retention is unlimited",
            "With max_slot_wal_keep_size = -1 a slot nobody reads keeps WAL until the disk is full (2026-04 postmortem). A limit trades that for slots that can be lost (S204).",
            "postmortem 2026-04"),
        Rule("S105", Severity.NOTE, "server is not PostgreSQL 16",
            "The bridge, its tests and its catalog queries are built against PostgreSQL 16; older releases lack columns the reports read and are shown without them.",
            "README"),
        Rule("S106", Severity.NOTE, "source is in recovery",
            "A standby can host logical slots (PostgreSQL 16) but cannot take source ops; the DBA interface needs the primary.",
            "ADR 0007"),
        Rule("S201", Severity.ERROR, "the bridge's slot is missing",
            "The bridge streams from CDC_SLOT (deploy/bridge.env). A slot created anew starts at the position it is created at: changes before that are not in it.",
            "ADR 0003"),
        Rule("S202", Severity.ERROR, "the bridge's slot is not a pgoutput slot",
            "The bridge decodes pgoutput protocol 1 (ADR 0002); a physical slot or a slot of another output plugin sends something else.",
            "ADR 0002"),
        Rule("S203", Severity.ERROR, "the bridge's slot is in another database",
            "A logical slot decodes the database it was created in; the bridge's slot must be in the database it reads (PGDATABASE, or the rehearsal clone).",
            "ADR 0011"),
        Rule("S204", Severity.ERROR, "slot lost",
            "wal_status lost: the WAL the slot needed was removed. The slot can no longer be read, and what it had not delivered is no longer in the WAL.",
            "PostgreSQL: pg_replication_slots"),
        Rule("S205", Severity.WARNING, "slot unreserved",
            "wal_status unreserved: the slot needs WAL beyond max_slot_wal_keep_size. It is lost at the next checkpoint unless its consumer catches up first.",
            "PostgreSQL: pg_replication_slots"),
        Rule("S206", Severity.WARNING, "inactive slot retains a lot of WAL",
            "A slot keeps the whole cluster's WAL from its restart position on, read or not. Its owner decides what happens to it: cdcctl drops only rehearsal slots (rehearse drop, rehearse gc).",
            "ADR 0011"),
        Rule("S207", Severity.WARNING, "more live rehearsals than allowed",
            "At most three rehearsals are live at a time; each one's slot retains WAL for the cluster (2026-04 postmortem).",
            "ADR 0011"),
        Rule("S208", Severity.ERROR, "slot invalidated by a recovery conflict",
            "On a standby, a logical slot is invalidated when the primary removes catalog rows it still needs; it cannot be read again.",
            "PostgreSQL: pg_replication_slots"),
        Rule("S209", Severity.WARNING, "slot holds back catalog vacuum",
            "A logical slot keeps the system catalogs from being vacuumed past its catalog_xmin; a slot far behind makes them grow, and in the end threatens transaction ID wraparound.",
            "PostgreSQL: logical decoding"),
        Rule("S210", Severity.NOTE, "the bridge's slot is in use",
            "A process is streaming from the bridge's slot. While it is, `cdcctl sync-once`, `run` and `source peek` on that slot are refused.",
            "PostgreSQL: replication slots"),
        Rule("S211", Severity.NOTE, "temporary slot",
            "A temporary slot belongs to one session and disappears with it; it is usually a tool's or a test's.",
            "PostgreSQL: replication slots"),
        Rule("S301", Severity.ERROR, "the bridge's publication is missing",
            "The bridge names its publication when it starts streaming (CDC_PUBLICATION); without it the stream is refused.",
            "ADR 0007"),
        Rule("S302", Severity.WARNING, "table in tables.yaml is not published",
            "No change of the table reaches the bridge, so its warehouse table changes only by snapshot reads. A table joins the publication through a source op (ADR 0007) once it has an identity (ADR 0014).",
            "ADR 0007"),
        Rule("S303", Severity.NOTE, "published table not in tables.yaml",
            "The bridge skips changes of relations no entry names; `cdcctl status` lists them as skipped relations.",
            "ADR 0004"),
        Rule("S304", Severity.WARNING, "partitioned table published as its partitions",
            "Without publish_via_partition_root, changes of a partitioned table arrive under each partition's name, which no tables.yaml entry names (set_partition_root, ADR 0007).",
            "ADR 0007"),
        Rule("S305", Severity.ERROR, "the publication does not publish inserts and updates",
            "The bridge keeps raw tables current from inserts and updates; a publication without either leaves rows behind.",
            "ADR 0002"),
        Rule("S306", Severity.WARNING, "published with a column list or row filter",
            "The bridge expects whole rows of every change of a published table; a column list leaves columns out of every message and a row filter leaves changes out.",
            "ADR 0004"),
        Rule("S307", Severity.NOTE, "publication covers tables without naming them",
            "A FOR ALL TABLES or FOR TABLES IN SCHEMA publication takes in new tables without a source op; the ledger (ADR 0007) no longer says what is published.",
            "ADR 0007"),
        Rule("S308", Severity.WARNING, "tables.yaml names a relation the source does not have",
            "Renamed, dropped, or a typo. `cdcctl policy lint` reports the same (P400) with the entry's columns.",
            "ADR 0004"),
        Rule("S401", Severity.ERROR, "published table without a usable replica identity",
            "The publication publishes UPDATE or DELETE and the table has no identity to send for the old row, so the source refuses the storefront's UPDATE and DELETE on it.",
            "ADR 0014"),
        Rule("S402", Severity.WARNING, "table in tables.yaml without a usable replica identity",
            "The table is not published yet. Published as it is, by a publication that publishes UPDATE or DELETE, its UPDATEs and DELETEs would be refused at the source.",
            "ADR 0014"),
        Rule("S403", Severity.WARNING, "merge key differs from the replica identity",
            "The identity is what an UPDATE or DELETE carries for the old row; the applier finds the row by the merge key. When they differ, a change of key columns or a delete cannot be matched.",
            "ADR 0014"),
        Rule("S404", Severity.WARNING, "identity index cannot serve",
            "The table's identity is USING INDEX, but no valid index is marked: Postgres then sends no old key, as with NOTHING.",
            "ADR 0014"),
        Rule("S405", Severity.NOTE, "replica identity FULL",
            "Every UPDATE and DELETE carries the whole old row. FULL is the storefront DBAs' setting, made for a consumer of theirs; the data team does not change it.",
            "ADR 0014"),
        Rule("S406", Severity.WARNING, "partitions without a usable replica identity",
            "Postgres checks UPDATE and DELETE against the partition a row is in, so a partitioned table is only as publishable as its weakest partition.",
            "ADR 0014"),
        Rule("S407", Severity.ERROR, "column list does not cover the replica identity",
            "A published column list must include every identity column, or the source refuses UPDATE and DELETE on the table.",
            "ADR 0014"),
        Rule("S501", Severity.WARNING, "long open transaction",
            "Decoding cannot move past the start of the oldest transaction open when it began, and a long transaction is decoded only at its commit (2024-09 postmortem).",
            "postmortem 2024-09"),
        Rule("S502", Severity.NOTE, "sessions of other roles not visible",
            "Without pg_read_all_stats the bridge's role sees other roles' sessions but not their transactions; S501 covers only what it sees.",
            "PostgreSQL: pg_stat_activity"),
        Rule("S503", Severity.NOTE, "slot spilled transactions to disk",
            "A transaction larger than logical_decoding_work_mem is spilled to disk while it is decoded. Spills slow a slot's reading; they lose nothing.",
            "postmortem 2024-09"),
    )

    private val byCode = all.associateBy { it.code }

    fun rule(code: String): Rule = byCode[code] ?: throw IllegalArgumentException("no health rule $code")

    fun finding(code: String, subject: String, message: String): HealthFinding = HealthFinding(code, rule(code).severity, subject, message)

    fun explain(code: String): String {
        val r = byCode[code.uppercase()] ?: return "no rule $code; the rules are ${all.joinToString(", ") { it.code }}"
        return "${r.code} (${r.severity.label}): ${r.title}\n${r.why}\nSee: ${r.reference}"
    }

    fun list(): String = all.joinToString("\n") { "${it.code}  ${it.severity.label.padEnd(7)}  ${it.title}" }
}
