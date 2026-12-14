package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.ChangeOp
import com.fernbrook.cdc.core.HouseClock
import com.fernbrook.cdc.core.Json
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.SourceChange
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.TablePolicy
import com.fernbrook.cdc.warehouse.Warehouse
import java.sql.PreparedStatement
import java.time.Instant

/**
 * `hist.<table>_changes` (ADR 0009): one row per change received, with the new tuple's columns
 * masked as in `raw`, the change's position (`_cdc_lsn` of its transaction, `_cdc_seq` within
 * it) and `_old_key`, the old tuple's identity columns as the source sent them.
 */
class HistoryWriter(private val warehouse: Warehouse, private val masker: Masker, private val loader: BulkLoader? = null) {
    private val statements = HashMap<String, PreparedStatement>()

    fun append(table: TablePolicy, shape: TableShape, change: SourceChange, lsn: Lsn, commitTime: Instant?) {
        val values = change.newValues ?: change.oldValues?.filterKeys { it in table.key } ?: emptyMap()
        val columns = shape.histColumns.keys.filter { it !in TableShape.BOOKKEEPING && it in values }
        val all = listOf("_cdc_lsn", "_cdc_seq", "_cdc_op", "_cdc_commit_ts", "_cdc_synced_at") + columns + "_old_key"
        val row = ArrayList<String?>(all.size)
        row += lsn.value.toString()
        row += change.seq.toString()
        row += change.op.code
        row += commitTime?.toString()
        row += HouseClock.now().toString()
        for (c in columns) row += Applier.bindText(masker.apply(table.decide(c), values[c]))
        val oldKey = change.oldValues?.let { old ->
            old.filterKeys { it in change.relation.identityColumns }.mapValues { (_, v) -> Applier.bindText(v) }
        }
        row += oldKey?.let { Json.write(it) }
        if (loader != null && change.op == ChangeOp.SNAPSHOT) {
            loader.stageInsert(shape.histName, all, all.map { shape.histColumns.getValue(it) }, row)
            return
        }
        val st = statements.getOrPut("${table.name}:${columns.joinToString(",")}") {
            warehouse.connection.prepareStatement(
                "INSERT INTO ${shape.histName} (${all.joinToString(", ") { "\"$it\"" }}) VALUES (" +
                    all.joinToString(", ") { "CAST(? AS ${shape.histColumns.getValue(it)})" } + ")"
            )
        }
        row.forEachIndexed { i, v -> st.setString(i + 1, v) }
        st.executeUpdate()
    }

    fun close() {
        statements.values.forEach { runCatching { it.close() } }
        statements.clear()
    }
}
