package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn

/**
 * Builders for source snapshots without a database: the health checks are pure functions of a
 * [SourceSnapshot], so most of their tests build one here. Positions and names are made up and
 * kept away from anything a real cluster of ours has.
 */
object HealthFixtures {
    const val SLOT = "bridge_test"
    const val PUBLICATION = "pub_test"

    fun settings(
        version: Int = 160004,
        walLevel: String = "logical",
        maxSlots: Int = 10,
        maxSenders: Int = 10,
        keep: Long? = 4L shl 30,
        segment: Long = 16L shl 20,
        recovery: Boolean = false,
    ) = ReplicationSettings(
        serverVersionNum = version,
        walLevel = walLevel,
        maxReplicationSlots = maxSlots,
        maxWalSenders = maxSenders,
        maxSlotWalKeepSize = keep,
        walKeepSize = 0,
        walSegmentSize = segment,
        walBlockSize = 8192,
        walSenderTimeoutMs = 60_000,
        logicalDecodingWorkMem = 64L shl 20,
        inRecovery = recovery,
    )

    fun slot(
        name: String,
        confirmed: String? = "3/1A000000",
        restart: String? = "3/19F00000",
        plugin: String? = "pgoutput",
        type: String = "logical",
        database: String? = "store",
        active: Boolean = false,
        pid: Int? = null,
        wal: WalStatus = WalStatus.RESERVED,
        catalogXminAge: Long? = 1_000,
        temporary: Boolean = false,
        conflicting: Boolean? = false,
        safeWalSize: Long? = null,
    ) = SlotState(
        name = name, plugin = plugin, slotType = type, database = database, temporary = temporary, active = active,
        activePid = pid, xminAge = null, catalogXminAge = catalogXminAge, restartLsn = restart?.let { Lsn.parse(it) },
        confirmedFlush = confirmed?.let { Lsn.parse(it) }, walStatus = wal, safeWalSize = safeWalSize, twoPhase = false,
        conflicting = conflicting,
    )

    fun pk(name: String, vararg columns: String) =
        KeyIndex(name, primary = true, valid = true, immediate = true, partial = false, expressions = false,
            columns = columns.toList(), allNotNull = true, isIdentity = false)

    fun unique(name: String, vararg columns: String, notNull: Boolean = true, partial: Boolean = false, identity: Boolean = false,
               valid: Boolean = true, deferrable: Boolean = false) =
        KeyIndex(name, primary = false, valid = valid, immediate = !deferrable, partial = partial, expressions = false,
            columns = columns.toList(), allNotNull = notNull, isIdentity = identity)

    fun table(
        relation: String,
        mode: IdentityMode = IdentityMode.DEFAULT,
        columns: List<String> = listOf("id", "name", "updated_at"),
        indexes: List<KeyIndex> = listOf(pk(relation.substringAfter('.') + "_pkey", "id")),
        leaves: List<LeafIdentity> = emptyList(),
        root: String? = null,
    ) = RelationIdentity(relation, if (leaves.isEmpty()) "table" else "partitioned table", mode, columns, indexes, leaves, root)

    fun publication(
        vararg tables: String,
        publish: List<String> = listOf("insert", "update", "delete"),
        viaRoot: Boolean = false,
        members: List<PublicationMember>? = null,
        roots: Map<String, String> = emptyMap(),
        allTables: Boolean = false,
        schemas: List<String> = emptyList(),
        name: String = PUBLICATION,
    ) = PublicationDetail(
        name = name, owner = "store_owner", allTables = allTables, publish = publish, viaRoot = viaRoot,
        members = members ?: tables.filter { it !in roots }.map { PublicationMember(it, "table", null, null) },
        schemas = schemas, effective = tables.toList().sorted(), roots = roots,
    )

    fun snapshot(
        slots: List<SlotState> = listOf(slot(SLOT)),
        publication: PublicationDetail? = publication("app.widgets"),
        identities: List<RelationIdentity> = listOf(table("app.widgets")),
        missing: List<String> = emptyList(),
        settings: ReplicationSettings = settings(),
        current: String = "3/1B000000",
        activity: ActivityView = ActivityView.EMPTY,
        database: String = "store",
    ) = SourceSnapshot(
        database = database,
        settings = settings,
        current = Lsn.parse(current),
        slots = slots,
        activity = activity,
        publications = listOfNotNull(publication?.name),
        publication = publication,
        identities = identities.associateBy { it.relation } + missing.associateWith { null },
    )

    fun refs(vararg pairs: Pair<String, String>, key: List<String> = listOf("id")): List<PolicyTableRef> =
        pairs.map { (table, source) -> PolicyTableRef(table, source, key) }

    fun check(snapshot: SourceSnapshot, refs: List<PolicyTableRef> = refs("widgets" to "app.widgets"),
              thresholds: HealthThresholds = HealthThresholds.DEFAULT): HealthReport =
        SourceHealth(SLOT, PUBLICATION, thresholds).check(snapshot, refs)

    fun HealthReport.codes(): List<String> = findings.map { it.code }

    fun HealthReport.finding(code: String): HealthFinding =
        findings.firstOrNull { it.code == code } ?: error("no $code in:\n" + findings.joinToString("\n") { it.render() })
}
