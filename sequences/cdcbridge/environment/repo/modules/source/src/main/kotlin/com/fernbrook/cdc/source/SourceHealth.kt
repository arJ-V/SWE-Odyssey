package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.SlotRetention
import com.fernbrook.cdc.core.WalSizes
import com.fernbrook.cdc.policy.Severity

/** Where the health checks draw their lines. The defaults suit the dev cluster and production alike. */
data class HealthThresholds(
    /** An inactive slot retaining more than this is reported (S206). */
    val inactiveRetainedBytes: Long = 1L shl 30,
    /** A slot whose catalog_xmin is older than this many transactions is reported (S209). */
    val catalogXminAge: Long = 100_000_000,
    /** Transactions open at least this long are reported (S501). */
    val openTransactionSeconds: Long = 300,
    /** Slots or WAL senders in use at or above this share of the maximum are reported (S102, S103). */
    val capacityShare: Double = 0.8,
    /** Live rehearsals allowed (ADR 0011). */
    val maxRehearsals: Int = 3,
) {
    companion object {
        val DEFAULT = HealthThresholds()
    }
}

/** A slot with what the report derives from it at the snapshot's position. */
data class SlotRow(
    val state: SlotState,
    val role: SlotRole,
    val behind: Long?,
    val retention: SlotRetention?,
    val stats: SlotDecodingStats?,
)

/**
 * One relation in the identity section: a policy table's source, or a table the publication
 * carries, or (with `--schema`) any table of the schema. [tables] are the tables.yaml entries fed
 * from it, [key] the merge key they declare.
 */
data class IdentityRow(
    val relation: String,
    val tables: List<String>,
    val key: List<String>?,
    val published: Boolean,
    val identity: RelationIdentity?,
) {
    /** Null when there is nothing to compare (no entry, or no such relation). */
    val keyMatches: Boolean? get() = if (key == null || identity == null) null else identity.keyMatches(key)
}

class HealthReport(
    val snapshot: SourceSnapshot,
    val bridgeSlot: String,
    val slots: List<SlotRow>,
    val membership: MembershipReport,
    val identities: List<IdentityRow>,
    findings: List<HealthFinding>,
) {
    val findings: List<HealthFinding> = findings.sortedWith(compareBy({ it.code }, { it.subject }, { it.message }))

    fun count(severity: Severity): Int = findings.count { it.severity == severity }

    /** 1 with errors, or with warnings under [strict]; else 0 (as `policy lint`). */
    fun exitCode(strict: Boolean = false): Int = when {
        count(Severity.ERROR) > 0 -> 1
        strict && count(Severity.WARNING) > 0 -> 1
        else -> 0
    }

    fun summary(): String = "${count(Severity.ERROR)} error(s), ${count(Severity.WARNING)} warning(s), ${count(Severity.NOTE)} note(s)"
}

/**
 * `cdcctl source health`: the source as the bridge depends on it. It reads the server's
 * replication settings, every slot (the bridge's, rehearsals', and other consumers', which it
 * lists and never reads from or moves), the bridge's publication against tables.yaml, and the
 * replica identities of the tables involved, then reports findings by [HealthRules]. Like
 * `policy lint` it reports only; it changes nothing at the source.
 */
class SourceHealth(
    private val bridgeSlot: String,
    private val publication: String,
    private val thresholds: HealthThresholds = HealthThresholds.DEFAULT,
) {
    private val findings = ArrayList<HealthFinding>()

    companion object {
        /**
         * Reads [source] (its database, the bridge's slot and publication from its config) and
         * checks it against [refs]; what `cdcctl source health` runs.
         */
        fun run(source: Source, refs: List<PolicyTableRef>, schema: String? = null,
                thresholds: HealthThresholds = HealthThresholds.DEFAULT): HealthReport {
            val config = source.config
            val snapshot = SourceSnapshotReader(source).read(config.publication, refs.map { it.source }, schema, thresholds.openTransactionSeconds)
            return SourceHealth(config.slot, config.publication, thresholds).check(snapshot, refs)
        }
    }

    private fun add(code: String, subject: String, message: String) {
        findings += HealthRules.finding(code, subject, message)
    }

    fun check(snapshot: SourceSnapshot, refs: List<PolicyTableRef>): HealthReport {
        findings.clear()
        val slotRows = snapshot.slots.map { s ->
            SlotRow(s, s.role(bridgeSlot), s.behind(snapshot.current), s.retention(snapshot.current, snapshot.settings.geometry),
                snapshot.activity.stats(s.name))
        }
        val membership = MembershipReport.build(publication, snapshot.publication, refs, snapshot.identities)
        val identityRows = identityRows(snapshot, refs)

        checkSettings(snapshot)
        checkSlots(snapshot, slotRows)
        checkPublication(snapshot, membership)
        checkIdentities(snapshot, identityRows)
        checkActivity(snapshot)
        return HealthReport(snapshot, bridgeSlot, slotRows, membership, identityRows, findings.toList())
    }

    private fun identityRows(snapshot: SourceSnapshot, refs: List<PolicyTableRef>): List<IdentityRow> {
        val bySource = refs.groupBy { it.source }
        val published = snapshot.publication?.let { p -> p.effective.map { p.rootOf(it) }.toSet() } ?: emptySet()
        val relations = (snapshot.identities.keys + bySource.keys).toSortedSet()
        return relations.map { rel ->
            val entries = bySource[rel].orEmpty()
            IdentityRow(rel, entries.map { it.table }, entries.firstOrNull()?.key, rel in published, snapshot.identities[rel])
        }
    }

    private fun checkSettings(s: SourceSnapshot) {
        val settings = s.settings
        if (!settings.logical) add("S101", "wal_level", "is ${settings.walLevel}")
        val slotsUsed = s.slots.size
        if (atCapacity(slotsUsed, settings.maxReplicationSlots)) {
            add("S102", "max_replication_slots", "$slotsUsed of ${settings.maxReplicationSlots} in use")
        }
        val senders = s.activity.walSenders.size
        if (atCapacity(senders, settings.maxWalSenders)) {
            add("S103", "max_wal_senders", "$senders of ${settings.maxWalSenders} in use")
        }
        if (settings.maxSlotWalKeepSize == null) add("S104", "max_slot_wal_keep_size", "-1 (unlimited)")
        if (settings.majorVersion != 16) add("S105", "server", "PostgreSQL ${settings.versionText}")
        if (settings.inRecovery) add("S106", "server", "pg_is_in_recovery() is true")
    }

    private fun atCapacity(used: Int, max: Int): Boolean = max > 0 && used >= Math.ceil(max * thresholds.capacityShare)

    private fun checkSlots(s: SourceSnapshot, rows: List<SlotRow>) {
        val bridge = rows.firstOrNull { it.role == SlotRole.BRIDGE }
        if (bridge == null) {
            add("S201", bridgeSlot, "no such slot at the source")
        } else {
            val st = bridge.state
            if (!st.logical || st.plugin != "pgoutput") add("S202", st.name, "${st.slotType} slot, plugin ${st.plugin ?: "none"}")
            if (st.logical && st.database != null && st.database != s.database) {
                add("S203", st.name, "slot is in database ${st.database}; the bridge reads ${s.database}")
            }
            if (st.active) add("S210", st.name, "active${st.activePid?.let { " (pid $it)" } ?: ""}")
        }
        for (row in rows) {
            val st = row.state
            when (st.walStatus) {
                WalStatus.LOST -> add("S204", st.name, "wal_status lost")
                WalStatus.UNRESERVED -> add("S205", st.name, "wal_status unreserved" +
                    (st.safeWalSize?.let { ", ${WalSizes.pretty(it)} until removal" } ?: ""))
                else -> Unit
            }
            if (st.conflicting == true) add("S208", st.name, "conflicting")
            val retention = row.retention
            if (!st.active && retention != null && retention.retained.bytes > thresholds.inactiveRetainedBytes) {
                add("S206", st.name, "inactive ${row.role.label} slot; ${retention.describe()}")
            }
            val age = st.catalogXminAge
            if (age != null && age > thresholds.catalogXminAge) add("S209", st.name, "catalog_xmin is $age transactions old")
            if (st.temporary) add("S211", st.name, "temporary${st.activePid?.let { ", held by pid $it" } ?: ""}")
            val stats = row.stats
            if (stats != null && stats.spillTxns > 0) {
                add("S503", st.name, "${stats.spillTxns} transaction(s) spilled, ${WalSizes.pretty(stats.spillBytes)} in total" +
                    (stats.statsReset?.let { " since $it" } ?: ""))
            }
        }
        val rehearsals = rows.filter { it.role == SlotRole.REHEARSAL }
        if (rehearsals.size > thresholds.maxRehearsals) {
            add("S207", "rehearsals", "${rehearsals.size} rehearsal slot(s): ${rehearsals.joinToString(", ") { it.state.name }}")
        }
    }

    private fun checkPublication(s: SourceSnapshot, m: MembershipReport) {
        val p = m.detail
        if (p == null) {
            add("S301", publication, "no such publication at the source" +
                if (s.publications.isEmpty()) "" else " (it has: ${s.publications.joinToString(", ")})")
            return
        }
        val missingOps = listOf("insert", "update").filter { !p.publishes(it) }
        if (missingOps.isNotEmpty()) add("S305", p.name, "does not publish ${missingOps.joinToString(" or ")}")
        if (p.allTables) add("S307", p.name, "FOR ALL TABLES")
        if (p.schemas.isNotEmpty()) add("S307", p.name, "FOR TABLES IN SCHEMA ${p.schemas.joinToString(", ")}")
        for (row in m.rows) {
            val where = "${row.ref.source} (${row.ref.table})"
            when (row.state) {
                MembershipState.MISSING -> add("S308", where, "the source has no such relation")
                MembershipState.NOT_PUBLISHED -> add("S302", where, "not in ${p.name}")
                MembershipState.AS_PARTITIONS -> add("S304", where,
                    "${row.leavesPublished} of ${row.leavesTotal} partition(s) published under their own names")
                MembershipState.PUBLISHED -> Unit
            }
            if (row.columnList != null) add("S306", where, "column list (${row.columnList.joinToString(", ")})")
            if (row.rowFilter != null) add("S306", where, "row filter ${row.rowFilter}")
        }
        for (t in m.unclaimed) add("S303", t, "in ${p.name}, no tables.yaml entry")
    }

    private fun checkIdentities(s: SourceSnapshot, rows: List<IdentityRow>) {
        val needsIdentity = s.publication?.needsIdentity ?: true
        for (row in rows) {
            val id = row.identity ?: continue
            val where = row.relation
            if (id.mode == IdentityMode.INDEX && id.identityIndex == null) add("S404", where, "REPLICA IDENTITY USING INDEX, no index marked")
            if (id.mode == IdentityMode.FULL && (row.published || row.tables.isNotEmpty())) add("S405", where, "every column is sent for the old row")
            if (id.partitioned) {
                val refusing = id.refusingLeaves
                if (refusing.isNotEmpty() && (row.published || row.tables.isNotEmpty())) {
                    add("S406", where, "${refusing.size} of ${id.leaves.size} partition(s): " +
                        refusing.take(3).joinToString(", ") { "${it.relation} ${it.mode.text}" } + if (refusing.size > 3) ", ..." else "")
                }
            }
            val refuses = if (id.partitioned) id.leaves.isNotEmpty() && id.leaves.all { it.refusesUpdates } else id.refusesUpdates
            if (refuses) {
                when {
                    row.published && needsIdentity -> add("S401", where, "identity ${id.describe()}; ${s.publication?.name} publishes ${publishedChanges(s)}")
                    !row.published && row.tables.isNotEmpty() -> add("S402", where, "identity ${id.describe()}")
                }
            }
            if (row.key != null && row.keyMatches == false && !refuses) {
                add("S403", where, "tables.yaml key (${row.key.joinToString(", ")}); identity ${id.describe()}")
            }
            val member = s.publication?.member(where)
            val identityColumns = id.oldKeyColumns
            if (member?.columns != null && identityColumns != null && id.mode != IdentityMode.FULL) {
                val uncovered = identityColumns.filter { it !in member.columns }
                if (uncovered.isNotEmpty()) add("S407", where, "column list leaves out ${uncovered.joinToString(", ")}")
            }
        }
    }

    private fun publishedChanges(s: SourceSnapshot): String =
        s.publication?.publish?.filter { it == "update" || it == "delete" }?.joinToString(" and ") ?: ""

    private fun checkActivity(s: SourceSnapshot) {
        for (t in s.activity.openTransactions) {
            add("S501", "pid ${t.pid}", "transaction open ${t.transactionSeconds} s" +
                listOfNotNull(t.user?.let { "user $it" }, t.applicationName?.takeIf { it.isNotEmpty() }?.let { "application $it" },
                    t.database?.let { "database $it" }, t.state).joinToString(", ", " (", ")"))
        }
        if (s.activity.hiddenSessions > 0) add("S502", "pg_stat_activity", "${s.activity.hiddenSessions} process(es) of other roles")
    }
}
