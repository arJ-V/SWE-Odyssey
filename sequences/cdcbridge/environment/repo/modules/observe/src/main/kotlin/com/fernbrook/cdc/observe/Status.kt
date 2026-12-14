package com.fernbrook.cdc.observe

import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.SourceInspector
import com.fernbrook.cdc.warehouse.Meta
import com.fernbrook.cdc.warehouse.Warehouse

data class SchemaDrift(val table: String, val sourceOnly: List<String>, val warehouseOnly: List<String>)

/**
 * `cdcctl status`: the slot, the warehouse's checkpoint, rows per table, relations the stream
 * skipped, and columns that differ between the source and the warehouse.
 */
class Status(private val source: Source, private val warehouse: Warehouse, private val policy: Policy, private val slot: String) {

    fun drift(): List<SchemaDrift> {
        val inspector = SourceInspector(source)
        return policy.tables.values.mapNotNull { t ->
            val sourceColumns = runCatching { inspector.describe(t.source).columns.map { it.name } }.getOrNull() ?: return@mapNotNull null
            val raw = warehouse.columns("raw", t.name).keys.filter { !it.startsWith("_cdc_") }
            if (raw.isEmpty()) return@mapNotNull null
            val sourceOnly = sourceColumns.filter { it !in raw && !t.decides(it) }
            val warehouseOnly = raw.filter { it !in sourceColumns }
            if (sourceOnly.isEmpty() && warehouseOnly.isEmpty()) null else SchemaDrift(t.name, sourceOnly.sorted(), warehouseOnly.sorted())
        }
    }

    fun render(running: Boolean): String = buildString {
        val meta = Meta(warehouse)
        val slotInfo = SourceInspector(source).slot(slot)
        val checkpoint = meta.checkpoint(slot)
        val production = meta.productionId()
        val sourceId = runCatching { source.systemIdentifier() }.getOrNull()
        append("bridge: ${if (running) "running" else "stopped"}\n")
        append("production: ${production ?: "unknown"}")
        if (sourceId != null && production != null && sourceId != production) append(" (source is $sourceId: wrong warehouse)")
        append('\n')
        if (slotInfo == null) {
            append("slot $slot: MISSING at the source\n")
        } else {
            append("slot ${slotInfo.name}: confirmed ${slotInfo.confirmedFlush}, restart ${slotInfo.restart}, ${if (slotInfo.active) "active" else "inactive"}, wal ${slotInfo.walStatus}\n")
        }
        if (checkpoint != null) {
            append("warehouse: committed through ${checkpoint.committed}, confirmed ${checkpoint.confirmed}\n")
            val pos = slotInfo?.confirmedFlush
            if (pos != null && pos < checkpoint.confirmed) {
                append("source restored since this warehouse was attached: run `cdcctl warehouse restore`\n")
            }
        }
        val current = runCatching { source.currentWalLsn() }.getOrNull()
        val confirmedAt = slotInfo?.confirmedFlush
        if (current != null && confirmedAt != null) {
            append("lag: ${current.value - confirmedAt.value} byte(s) of WAL behind the source\n")
        }
        append("tables:\n")
        for (t in policy.tables.values.sortedBy { it.name }) {
            val n = runCatching { (warehouse.scalar("SELECT count(*) FROM raw.${t.name}") as Number).toLong() }.getOrNull()
            append("  ${t.name}: ${n ?: "no raw table"}\n")
        }
        val skipped = meta.skipped(slot)
        if (skipped.isNotEmpty()) {
            append("skipped relations (changes received for relations without a tables.yaml entry):\n")
            for ((relation, n) in skipped) append("  $relation: $n change(s)\n")
        }
        for (d in drift()) {
            if (d.sourceOnly.isNotEmpty()) append("${d.table}: source columns not in warehouse: ${d.sourceOnly.joinToString(", ")}\n")
            if (d.warehouseOnly.isNotEmpty()) append("${d.table}: warehouse columns gone at source: ${d.warehouseOnly.joinToString(", ")}\n")
        }
    }
}
