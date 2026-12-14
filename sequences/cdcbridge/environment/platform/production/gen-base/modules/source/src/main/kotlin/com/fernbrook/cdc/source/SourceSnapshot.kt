package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn
import java.sql.Connection

/**
 * Everything the source health report reads, taken once. The catalog reads (publications,
 * identities) run in one read-only REPEATABLE READ transaction, so they agree with each other
 * even while a source op runs. Slots and activity come from shared memory, not from MVCC
 * tables: they are read at the end, slots before the current WAL position, so no slot reads as
 * ahead of the server.
 */
data class SourceSnapshot(
    val database: String,
    val settings: ReplicationSettings,
    /** The server's current WAL insert position (on a standby, the last replayed). */
    val current: Lsn,
    val slots: List<SlotState>,
    val activity: ActivityView,
    val publications: List<String>,
    /** The publication asked for, or null when the source has none of that name. */
    val publication: PublicationDetail?,
    /** Each relation asked about, or published, by name; null when the source has no such relation. */
    val identities: Map<String, RelationIdentity?>,
) {
    fun slot(name: String): SlotState? = slots.firstOrNull { it.name == name }

    fun identity(relation: String): RelationIdentity? = identities[relation]
}

/**
 * Reads a [SourceSnapshot]: the replication settings, the slots, the publication [publication]
 * and the identities of [relations] plus every table the publication carries. With [schema], the
 * identities of every table in that schema are read as well (`source health --schema app`).
 */
class SourceSnapshotReader(private val source: Source) {

    fun read(
        publication: String,
        relations: Collection<String>,
        schema: String? = null,
        minTransactionSeconds: Long = HealthThresholds.DEFAULT.openTransactionSeconds,
    ): SourceSnapshot = source.use { c -> read(c, publication, relations, schema, minTransactionSeconds) }

    fun read(
        c: Connection,
        publication: String,
        relations: Collection<String>,
        schema: String?,
        minTransactionSeconds: Long,
    ): SourceSnapshot {
        val autoCommit = c.autoCommit
        c.autoCommit = false
        try {
            c.createStatement().use { it.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY") }
            val database = c.rows("SELECT current_database() AS d").first()["d"]!!
            val settings = ReplicationSettings.read(c)
            val names = PublicationReader.names(c)
            val detail = PublicationReader.read(c, publication, settings.serverVersionNum)
            val wanted = LinkedHashSet<String>()
            wanted += relations
            detail?.effective?.forEach { wanted += detail.rootOf(it) }
            if (schema != null) wanted += IdentityReader.tablesOf(c, schema)
            val identities = wanted.sorted().associateWith { IdentityReader.read(c, it) }
            c.commit()

            val slots = SlotReader.read(c, settings.serverVersionNum)
            val current = currentPosition(c)
            val activity = ActivityReader.read(c, minTransactionSeconds)
            c.commit()
            return SourceSnapshot(database, settings, current, slots, activity, names, detail, identities)
        } catch (e: Exception) {
            runCatching { c.rollback() }
            throw e
        } finally {
            runCatching { c.autoCommit = autoCommit }
        }
    }

    companion object {
        /** `pg_current_wal_lsn()` on a primary; a standby has no insert position, so its last replayed one. */
        fun currentPosition(c: Connection): Lsn = Lsn.parse(
            c.rows(
                "SELECT (CASE WHEN pg_is_in_recovery() THEN pg_last_wal_replay_lsn() ELSE pg_current_wal_lsn() END)::text AS l"
            ).first()["l"]!!
        )
    }
}
