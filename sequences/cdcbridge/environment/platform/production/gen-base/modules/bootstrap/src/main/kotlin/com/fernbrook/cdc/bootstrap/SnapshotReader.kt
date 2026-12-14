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
 * Reads a table's rows from a consistent snapshot of the source (REPEATABLE READ) and hands them
 * on as SNAPSHOT changes, decoded through the same codec table as the stream. The snapshot's
 * position ([Snapshot.lsn]) is the WAL position when it was taken: stream changes after it are
 * newer than every row read.
 */
class SnapshotReader(private val source: Source) {
    data class Snapshot(val lsn: Lsn, val rows: Int)

    fun read(table: TablePolicy, where: String? = null, consume: (SourceChange, Lsn) -> Unit): Snapshot {
        val info = SourceInspector(source).describe(table.source)
        val relation = RelationMessage(
            relationId = 0,
            namespace = table.source.substringBefore('.'),
            name = table.source.substringAfter('.'),
            replicaIdentity = 'd',
            columns = info.columns.map { RelationColumn(it.name in table.key, it.name, it.typeOid, it.typmod) },
        )
        source.connect("cdcctl-snapshot").use { c ->
            c.autoCommit = false
            c.createStatement().use { it.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY") }
            val lsn = c.createStatement().use { st ->
                st.executeQuery("SELECT pg_current_wal_lsn()::text").use { rs -> rs.next(); Lsn.parse(rs.getString(1)) }
            }
            val select = relation.columns.joinToString(", ") { "\"${it.name}\"::text" }
            val order = table.key.joinToString(", ") { "\"$it\"" }
            var n = 0
            c.createStatement().use { st ->
                st.fetchSize = 2000
                st.executeQuery("SELECT $select FROM ${table.source}" + (where?.let { " WHERE $it" } ?: "") + " ORDER BY $order").use { rs ->
                    while (rs.next()) {
                        val values = LinkedHashMap<String, Any?>()
                        relation.columns.forEachIndexed { i, col ->
                            values[col.name] = Codecs.decode(col.typeOid, col.typmod, rs.getString(i + 1))
                        }
                        consume(SourceChange(relation, ChangeOp.SNAPSHOT, values, null, 0), lsn)
                        n++
                    }
                }
            }
            c.commit()
            return Snapshot(lsn, n)
        }
    }
}
