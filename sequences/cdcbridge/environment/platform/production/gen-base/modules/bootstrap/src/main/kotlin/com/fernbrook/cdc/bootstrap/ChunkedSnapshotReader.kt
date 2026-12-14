package com.fernbrook.cdc.bootstrap

import com.fernbrook.cdc.core.ChangeOp
import com.fernbrook.cdc.core.Codecs
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.RelationColumn
import com.fernbrook.cdc.core.RelationMessage
import com.fernbrook.cdc.core.SourceChange
import com.fernbrook.cdc.policy.TablePolicy
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.SourceInspector

/**
 * [SnapshotReader] in key ranges, for tables too big to read with one statement: one REPEATABLE
 * READ, READ ONLY transaction, the snapshot's position taken by its first statement, then
 * `SELECT ... WHERE key > last key ORDER BY key LIMIT chunkRows` until a chunk comes back short.
 *
 * Every chunk runs in the same transaction, so every chunk sees the same snapshot, and the rows
 * handed on are the rows [SnapshotReader] hands on for the same table, `where` and snapshot: the
 * same set of rows, each once, with the same values (the same codec table over the same `::text`
 * reads) and the same position on every change. The order differs: [SnapshotReader]'s `ORDER BY`
 * names the select list's text columns, so it hands keys on in text order (`10` before `9`), and
 * this reader goes in the key's own order, which the key's index serves. The applier does not
 * depend on the order (a snapshot carries each key once, all at one position).
 *
 * What changes is the shape of the work: each chunk is a short statement the source can plan as
 * an index range scan, instead of one statement that sorts the whole table before its first
 * row, and there is a [SnapshotProgress] after each chunk to say how far it is.
 *
 * Used by [Resync.table] only when it is given a chunk size; without one, resync reads whole as it
 * always has. The snapshot is still one transaction: a chunked read of a big table holds back the
 * source's vacuum horizon for as long as it runs, as the whole read does.
 */
class ChunkedSnapshotReader(
    private val source: Source,
    private val chunkRows: Int = DEFAULT_CHUNK_ROWS,
    private val progress: SnapshotProgress.Listener? = null,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    init {
        require(chunkRows in MIN_CHUNK_ROWS..MAX_CHUNK_ROWS) { "chunk size must be between $MIN_CHUNK_ROWS and $MAX_CHUNK_ROWS rows" }
    }

    fun read(table: TablePolicy, where: String? = null, consume: (SourceChange, Lsn) -> Unit): SnapshotReader.Snapshot {
        val info = SourceInspector(source).describe(table.source)
        val relation = RelationMessage(
            relationId = 0,
            namespace = table.source.substringBefore('.'),
            name = table.source.substringAfter('.'),
            replicaIdentity = 'd',
            columns = info.columns.map { RelationColumn(it.name in table.key, it.name, it.typeOid, it.typmod) },
        )
        val key = KeyRange.of(table.source, table.key, info.columns.map { Triple(it.name, it.type, it.notNull) })
        val select = relation.columns.joinToString(", ") { "\"${it.name}\"::text" }
        val filter = where?.let { "($it)" }
        val first = "SELECT $select FROM ${table.source}" + (filter?.let { " WHERE $it" } ?: "") +
            " ORDER BY ${key.orderBy} LIMIT $chunkRows"
        val next = "SELECT $select FROM ${table.source} WHERE " + listOfNotNull(filter, key.afterPredicate).joinToString(" AND ") +
            " ORDER BY ${key.orderBy} LIMIT $chunkRows"
        val started = clock()

        source.connect("cdcctl-snapshot").use { c ->
            c.autoCommit = false
            c.createStatement().use { it.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY") }
            val lsn = c.createStatement().use { st ->
                st.executeQuery("SELECT pg_current_wal_lsn()::text").use { rs -> rs.next(); Lsn.parse(rs.getString(1)) }
            }
            val estimate = estimate(c, table.source)
            var total = 0L
            var chunks = 0
            var after: List<String>? = null
            while (true) {
                val sql = if (after == null) first else next
                var n = 0
                var last: List<String?>? = null
                c.prepareStatement(sql).use { st ->
                    st.fetchSize = chunkRows
                    after?.forEachIndexed { i, v -> st.setString(i + 1, v) }
                    st.executeQuery().use { rs ->
                        while (rs.next()) {
                            val text = relation.columns.indices.map { rs.getString(it + 1) }
                            val values = LinkedHashMap<String, Any?>()
                            relation.columns.forEachIndexed { i, col -> values[col.name] = Codecs.decode(col.typeOid, col.typmod, text[i]) }
                            consume(SourceChange(relation, ChangeOp.SNAPSHOT, values, null, 0), lsn)
                            last = text
                            n++
                        }
                    }
                }
                total += n
                chunks++
                val done = n < chunkRows
                progress?.progress(SnapshotProgress(table.name, chunks, total, estimate, clock() - started, done))
                if (done) break
                after = key.keyOf(last!!)
            }
            c.commit()
            if (total > Int.MAX_VALUE) throw IllegalStateException("${table.name}: more rows than a snapshot count holds")
            return SnapshotReader.Snapshot(lsn, total.toInt())
        }
    }

    /** `reltuples` of the relation, or of its partitions for a partitioned table; null when never analysed. */
    private fun estimate(c: java.sql.Connection, relation: String): Long? {
        c.prepareStatement(
            "SELECT sum(greatest(c.reltuples, 0))::bigint, bool_or(c.reltuples >= 0) FROM pg_class c " +
                "WHERE c.oid = to_regclass(?) OR c.oid IN (SELECT inhrelid FROM pg_inherits WHERE inhparent = to_regclass(?))",
        ).use { st ->
            st.setString(1, relation)
            st.setString(2, relation)
            st.executeQuery().use { rs ->
                if (!rs.next()) return null
                val analysed = rs.getBoolean(2)
                return if (analysed) rs.getLong(1) else null
            }
        }
    }

    companion object {
        const val DEFAULT_CHUNK_ROWS = 10_000
        const val MIN_CHUNK_ROWS = 10
        const val MAX_CHUNK_ROWS = 1_000_000
    }
}
