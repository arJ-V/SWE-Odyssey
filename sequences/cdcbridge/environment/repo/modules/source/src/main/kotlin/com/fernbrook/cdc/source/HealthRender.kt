package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.WalSizes
import com.fernbrook.cdc.policy.Severity

/** The parts of the health report, as `--section` names them. */
enum class HealthSection(val label: String) {
    SERVER("server"),
    SLOTS("slots"),
    PUBLICATION("publication"),
    IDENTITY("identity"),
    FINDINGS("findings");

    companion object {
        fun parse(text: String): HealthSection =
            entries.firstOrNull { it.label == text.trim().lowercase() }
                ?: throw IllegalArgumentException("no section '$text'; the sections are ${entries.joinToString(", ") { it.label }}")
    }
}

/** `cdcctl source health` as text: one block per section, then the findings and their count. */
object HealthText {
    fun render(report: HealthReport, sections: Set<HealthSection> = HealthSection.entries.toSet(), notes: Boolean = true): String = buildString {
        val s = report.snapshot
        if (HealthSection.SERVER in sections) {
            append("source ${s.database}: ${s.settings.describe()}\n")
            append("at ${s.current}; slots ${s.slots.size} of ${s.settings.maxReplicationSlots}, ")
            append("wal senders ${s.activity.walSenders.size} of ${s.settings.maxWalSenders}\n")
        }
        if (HealthSection.SLOTS in sections) {
            append(blank()).append(slots(report))
        }
        if (HealthSection.PUBLICATION in sections) {
            append(blank()).append(publication(report.membership))
        }
        if (HealthSection.IDENTITY in sections) {
            append(blank()).append(identity(report.identities))
        }
        if (HealthSection.FINDINGS in sections) {
            append(blank())
            for (f in report.findings) if (notes || f.severity != Severity.NOTE) append(f.render()).append('\n')
            append(report.summary()).append('\n')
        }
    }.trimStart('\n')

    private fun blank() = "\n"

    fun slots(report: HealthReport): String {
        if (report.slots.isEmpty()) return "slots: none\n"
        val t = TextTable(listOf("slot", "role", "plugin", "database", "active", "confirmed", "behind", "restart", "retains", "wal_status"))
        for (r in report.slots) {
            val st = r.state
            t.row(
                st.name + if (st.temporary) " (temporary)" else "",
                r.role.label,
                if (st.logical) st.plugin ?: "-" else "(physical)",
                st.database ?: "-",
                if (st.active) "yes${st.activePid?.let { " ($it)" } ?: ""}" else "no",
                st.confirmedFlush ?: "-",
                r.behind?.let { WalSizes.pretty(it) } ?: "-",
                st.restartLsn ?: "-",
                r.retention?.let { WalSizes.pretty(it.retained.bytes) } ?: "-",
                st.walStatus.text,
            )
        }
        return "slots\n" + t.render()
    }

    fun publication(m: MembershipReport): String = buildString {
        val p = m.detail
        if (p == null) {
            append("publication ${m.publication}: missing\n")
            return@buildString
        }
        append("publication ${p.name} (owner ${p.owner}): publishes ${p.publish.joinToString(", ").ifEmpty { "nothing" }}; ")
        append("publish_via_partition_root ${if (p.viaRoot) "on" else "off"}; ")
        append("${p.members.size} table(s) by name")
        if (p.schemas.isNotEmpty()) append(", schemas ${p.schemas.joinToString(", ")}")
        if (p.allTables) append(", all tables")
        append('\n')
        val t = TextTable(listOf("tables.yaml", "source", "state"))
        for (r in m.rows) {
            val extra = buildList {
                if (r.state == MembershipState.AS_PARTITIONS || (r.state == MembershipState.NOT_PUBLISHED && r.leavesTotal > 0)) {
                    add("${r.leavesPublished} of ${r.leavesTotal} partition(s)")
                }
                r.columnList?.let { add("columns ${it.joinToString(", ")}") }
                r.rowFilter?.let { add("where $it") }
            }
            t.row(r.ref.table, r.ref.source, r.state.label + if (extra.isEmpty()) "" else " (${extra.joinToString("; ")})")
        }
        append(t.render())
        append("  published, no tables.yaml entry: ${m.unclaimed.joinToString(", ").ifEmpty { "none" }}\n")
    }

    fun identity(rows: List<IdentityRow>): String {
        if (rows.isEmpty()) return "replica identity: no tables\n"
        val t = TextTable(listOf("relation", "tables.yaml", "key", "identity", "published"))
        for (r in rows) {
            val id = r.identity
            val identity = when {
                id == null -> "no such relation"
                id.partitioned -> id.describe() + " (partitioned, ${id.leaves.size} partition(s)" +
                    (if (id.refusingLeaves.isNotEmpty()) ", ${id.refusingLeaves.size} without a usable identity" else "") + ")"
                else -> id.describe()
            }
            t.row(r.relation, r.tables.joinToString(", ").ifEmpty { "-" }, r.key?.joinToString(", ") ?: "-", identity,
                if (r.published) "yes" else "no")
        }
        return "replica identity\n" + t.render()
    }
}

/** `cdcctl source health --json`: the same report as one JSON document, for scripts and the on-call dashboard. */
object HealthJson {
    fun render(report: HealthReport): String = PrettyJson.write(document(report))

    fun document(report: HealthReport): Map<String, Any?> {
        val s = report.snapshot
        val st = s.settings
        return linkedMapOf(
            "database" to s.database,
            "current_lsn" to s.current.toString(),
            "server" to linkedMapOf(
                "version" to st.versionText,
                "wal_level" to st.walLevel,
                "max_replication_slots" to st.maxReplicationSlots,
                "max_wal_senders" to st.maxWalSenders,
                "max_slot_wal_keep_size" to st.maxSlotWalKeepSize,
                "wal_keep_size" to st.walKeepSize,
                "wal_segment_size" to st.walSegmentSize,
                "logical_decoding_work_mem" to st.logicalDecodingWorkMem,
                "in_recovery" to st.inRecovery,
            ),
            "bridge_slot" to report.bridgeSlot,
            "slots" to report.slots.map(::slot),
            "wal_senders" to s.activity.walSenders.map {
                linkedMapOf("pid" to it.pid, "user" to it.user, "application_name" to it.applicationName, "state" to it.state,
                    "sent_lsn" to it.sent?.toString(), "flush_lsn" to it.flushed?.toString(), "visible" to it.visible)
            },
            "publication" to publication(report.membership),
            "identities" to report.identities.map(::identity),
            "findings" to report.findings.map {
                linkedMapOf("code" to it.code, "severity" to it.severity.label, "subject" to it.subject, "message" to it.message)
            },
            "summary" to linkedMapOf(
                "errors" to report.count(Severity.ERROR),
                "warnings" to report.count(Severity.WARNING),
                "notes" to report.count(Severity.NOTE),
            ),
        )
    }

    private fun slot(r: SlotRow): Map<String, Any?> {
        val st = r.state
        return linkedMapOf(
            "name" to st.name,
            "role" to r.role.label,
            "type" to st.slotType,
            "plugin" to st.plugin,
            "database" to st.database,
            "temporary" to st.temporary,
            "active" to st.active,
            "active_pid" to st.activePid,
            "confirmed_flush_lsn" to st.confirmedFlush?.toString(),
            "restart_lsn" to st.restartLsn?.toString(),
            "behind_bytes" to r.behind,
            "retained_bytes" to r.retention?.retained?.bytes,
            "retained_segments" to r.retention?.segments,
            "wal_status" to st.walStatus.text,
            "safe_wal_size" to st.safeWalSize,
            "catalog_xmin_age" to st.catalogXminAge,
            "two_phase" to st.twoPhase,
            "conflicting" to st.conflicting,
            "spill_txns" to r.stats?.spillTxns,
            "spill_bytes" to r.stats?.spillBytes,
        )
    }

    private fun publication(m: MembershipReport): Map<String, Any?> {
        val p = m.detail
        return linkedMapOf(
            "name" to m.publication,
            "exists" to (p != null),
            "publish" to p?.publish,
            "via_partition_root" to p?.viaRoot,
            "all_tables" to p?.allTables,
            "schemas" to p?.schemas,
            "tables" to m.rows.map { r ->
                linkedMapOf(
                    "table" to r.ref.table,
                    "source" to r.ref.source,
                    "state" to r.state.name.lowercase(),
                    "partitions_published" to r.leavesPublished.takeIf { r.leavesTotal > 0 },
                    "partitions" to r.leavesTotal.takeIf { it > 0 },
                    "column_list" to r.columnList,
                    "row_filter" to r.rowFilter,
                )
            },
            "unclaimed" to m.unclaimed,
        )
    }

    private fun identity(r: IdentityRow): Map<String, Any?> {
        val id = r.identity
        return linkedMapOf(
            "relation" to r.relation,
            "exists" to (id != null),
            "tables" to r.tables,
            "key" to r.key,
            "published" to r.published,
            "kind" to id?.kind,
            "identity" to id?.mode?.text,
            "identity_index" to id?.identityIndex?.name,
            "primary_key" to id?.primaryKey?.columns,
            "old_key_columns" to id?.oldKeyColumns,
            "refuses_update_and_delete" to id?.refusesUpdates,
            "key_matches_identity" to r.keyMatches,
            "partitions" to id?.takeIf { it.partitioned }?.leaves?.size,
            "partitions_without_identity" to id?.takeIf { it.partitioned }?.refusingLeaves?.map { it.relation },
        )
    }
}
