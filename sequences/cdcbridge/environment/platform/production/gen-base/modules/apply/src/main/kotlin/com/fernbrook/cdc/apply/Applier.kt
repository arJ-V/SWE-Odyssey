package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.ChangeOp
import com.fernbrook.cdc.core.HouseClock
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.SourceChange
import com.fernbrook.cdc.core.SourceTransaction
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TablePolicy
import com.fernbrook.cdc.warehouse.Meta
import com.fernbrook.cdc.warehouse.Warehouse
import org.slf4j.LoggerFactory
import java.math.BigDecimal
import java.sql.PreparedStatement
import java.time.Instant

data class ApplyStats(var changes: Int = 0, var skipped: Int = 0, var ignoredDeletes: Int = 0) {
    operator fun plusAssign(o: ApplyStats) { changes += o.changes; skipped += o.skipped; ignoredDeletes += o.ignoredDeletes }
}

/**
 * The only writer of `raw` and `hist` (ADR 0002, 0009). Every change is merged into `raw.<table>`
 * by the table's key, and only if it is newer than the row's `_cdc_lsn`; every change received is
 * appended to `hist.<table>_changes`. Callers hold the warehouse transaction.
 */
class Applier(
    private val warehouse: Warehouse,
    private val policy: Policy,
    private val masker: Masker,
    private val slot: String,
    /** Snapshot rows (bootstrap, resync) are staged and written set-based at [flush]. */
    private val bulk: Boolean = false,
) {
    private val log = LoggerFactory.getLogger(Applier::class.java)
    private val tables = WarehouseTables(warehouse)
    private val loader = BulkLoader(warehouse)
    private val history = HistoryWriter(warehouse, masker, if (bulk) loader else null)
    private val meta = Meta(warehouse)
    private val statements = HashMap<String, PreparedStatement>()

    fun apply(transactions: List<SourceTransaction>): ApplyStats {
        val stats = ApplyStats()
        for (tx in transactions) stats += apply(tx)
        return stats
    }

    fun apply(tx: SourceTransaction): ApplyStats {
        val stats = ApplyStats()
        val skipped = HashMap<String, Int>()
        for (change in tx.changes) {
            val table = policy.forSource(change.table)
            if (table == null) {
                skipped.merge(change.table, 1, Int::plus)
                stats.skipped++
                continue
            }
            applyChange(table, change, tx.endLsn, tx.commitTime, stats)
        }
        for ((relation, n) in skipped) meta.recordSkipped(slot, relation, tx.endLsn, n)
        return stats
    }

    /** One change of a table the policy knows; also used by bootstrap and resync (op SNAPSHOT). */
    fun applyChange(table: TablePolicy, change: SourceChange, lsn: Lsn, commitTime: Instant?, stats: ApplyStats = ApplyStats()) {
        val shape = tables.shape(table.name)
        when (change.op) {
            ChangeOp.INSERT, ChangeOp.UPDATE, ChangeOp.SNAPSHOT -> {
                merge(table, shape, change, lsn, commitTime)
                history.append(table, shape, change, lsn, commitTime)
                stats.changes++
            }
            ChangeOp.DELETE -> {
                // Deletes are not replicated (ADR 0004): the row stays; history keeps the event.
                history.append(table, shape, change, lsn, commitTime)
                stats.ignoredDeletes++
            }
            ChangeOp.TRUNCATE -> log.warn("TRUNCATE of {} ignored (not replicated)", change.table)
        }
    }

    private fun merge(table: TablePolicy, shape: TableShape, change: SourceChange, lsn: Lsn, commitTime: Instant?) {
        val values = change.newValues ?: return
        val columns = shape.dataColumns.filter { it in values }
        val missingKey = table.key.filter { it !in columns }
        require(missingKey.isEmpty()) { "${change.table}: change without key column(s) $missingKey" }
        val bookkeeping = listOf("_cdc_lsn", "_cdc_op", "_cdc_commit_ts", "_cdc_synced_at")
        val all = columns + bookkeeping
        fun cast(c: String) = "CAST(? AS ${shape.rawColumns.getValue(c)})"
        val keyWhere = table.key.joinToString(" AND ") { "\"$it\" = ${cast(it)}" }
        // DuckDB 1.1's conditional ON CONFLICT DO UPDATE corrupts rows written earlier in the same
        // transaction, so the merge is an LSN-guarded UPDATE, then an INSERT when no row has the key.
        val update = statements.getOrPut("update:${table.name}:${columns.joinToString(",")}") {
            val set = all.filter { it !in table.key }.joinToString(", ") { "\"$it\" = ${cast(it)}" }
            warehouse.connection.prepareStatement(
                "UPDATE ${shape.rawName} SET $set WHERE $keyWhere AND (_cdc_lsn IS NULL OR _cdc_lsn < CAST(? AS BIGINT))"
            )
        }
        val exists = statements.getOrPut("exists:${table.name}") {
            warehouse.connection.prepareStatement("SELECT count(*) FROM ${shape.rawName} WHERE $keyWhere")
        }
        val insert = statements.getOrPut("insert:${table.name}:${columns.joinToString(",")}") {
            warehouse.connection.prepareStatement(
                "INSERT INTO ${shape.rawName} (${all.joinToString(", ") { "\"$it\"" }}) VALUES (${all.joinToString(", ") { cast(it) }})"
            )
        }
        val text = LinkedHashMap<String, String?>()
        for (c in columns) text[c] = bindText(masker.apply(table.decide(c), values[c]))
        text["_cdc_lsn"] = lsn.value.toString()
        text["_cdc_op"] = change.op.code
        text["_cdc_commit_ts"] = commitTime?.toString()
        text["_cdc_synced_at"] = HouseClock.now().toString()
        if (bulk && change.op == ChangeOp.SNAPSHOT) {
            loader.stageMerge(shape.rawName, all, all.map { shape.rawColumns.getValue(it) }, table.key, all.map { text[it] })
            return
        }
        var i = 1
        for (c in all.filter { it !in table.key }) update.setString(i++, text[c])
        for (k in table.key) update.setString(i++, text[k])
        update.setString(i, lsn.value.toString())
        if (update.executeUpdate() > 0) return
        i = 1
        for (k in table.key) exists.setString(i++, text[k])
        val present = exists.executeQuery().use { rs -> rs.next(); rs.getLong(1) > 0 }
        if (present) return
        i = 1
        for (c in all) insert.setString(i++, text[c])
        insert.executeUpdate()
    }

    /** Writes staged snapshot rows; inside the caller's warehouse transaction. */
    fun flush() = loader.flush()

    fun close() {
        statements.values.forEach { runCatching { it.close() } }
        statements.clear()
        history.close()
    }

    companion object {
        private val TIMESTAMPTZ = java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss.SSSSSSxxx")
        private val TIMESTAMP = java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss.SSSSSS")

        /** Values travel as text and are cast to the column's type by DuckDB. */
        fun bindText(value: Any?): String? = when (value) {
            null -> null
            is BigDecimal -> value.toPlainString()
            is java.time.OffsetDateTime -> value.format(TIMESTAMPTZ)
            is java.time.LocalDateTime -> value.format(TIMESTAMP)
            is ByteArray -> value.joinToString("") { "\\x%02X".format(it) }
            is List<*> -> value.joinToString(", ", "[", "]") { it?.toString() ?: "NULL" }
            else -> value.toString()
        }
    }
}
