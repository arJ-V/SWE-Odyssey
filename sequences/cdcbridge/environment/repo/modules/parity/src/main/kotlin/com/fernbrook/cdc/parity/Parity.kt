package com.fernbrook.cdc.parity

import com.fernbrook.cdc.bootstrap.SnapshotReader
import com.fernbrook.cdc.policy.Decision
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TablePolicy
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.warehouse.Warehouse
import java.math.BigDecimal
import java.time.OffsetDateTime
import java.time.temporal.ChronoUnit

data class Mismatch(val key: String, val column: String, val source: String?, val warehouse: String?)

data class TableParity(
    val table: String,
    val sourceRows: Int,
    val warehouseRows: Int,
    val missingInWarehouse: List<String>,
    val notAtSource: List<String>,
    val mismatches: List<Mismatch>,
) {
    val clean: Boolean get() = missingInWarehouse.isEmpty() && notAtSource.isEmpty() && mismatches.isEmpty()
}

/**
 * Source versus warehouse for one table, under the policy (runbook `parity-drift.md`): key sets,
 * then every column the warehouse keeps. Allowed columns compare as values, hashed columns by
 * hashing the source's value with the settings in force, redacted columns not at all.
 */
class Parity(
    private val source: Source,
    private val warehouse: Warehouse,
    private val policy: Policy,
    private val masker: Masker,
) {
    fun table(name: String): TableParity {
        val table = policy.table(name)
        val keep = table.warehouseColumns.filter { table.decide(it) != Decision.Redact }
        val wcols = warehouse.columns("raw", name).keys
        val compared = keep.filter { it in wcols }
        val warehouseRows = HashMap<String, Map<String, String?>>()
        warehouse.query("SELECT ${compared.joinToString(", ") { "\"$it\"" }} FROM raw.$name") { rs ->
            val row = compared.withIndex().associate { (i, c) -> c to canonical(rs.getObject(i + 1)) }
            warehouseRows[keyOf(table, row)] = row
        }
        val missing = ArrayList<String>()
        val mismatches = ArrayList<Mismatch>()
        val seen = HashSet<String>()
        var sourceRows = 0
        SnapshotReader(source).read(table) { change, _ ->
            sourceRows++
            val values = change.newValues!!
            val row = compared.associateWith { c -> canonical(masker.apply(table.decide(c), values[c])) }
            val key = keyOf(table, row)
            seen += key
            val w = warehouseRows[key]
            if (w == null) {
                missing += key
            } else {
                for (c in compared) if (w[c] != row[c]) mismatches += Mismatch(key, c, row[c], w[c])
            }
        }
        val notAtSource = warehouseRows.keys.filter { it !in seen }.sortedWith(KeyOrder)
        return TableParity(name, sourceRows, warehouseRows.size, missing.sortedWith(KeyOrder), notAtSource, mismatches)
    }

    companion object {
        fun keyOf(table: TablePolicy, row: Map<String, String?>): String = table.key.joinToString("|") { row[it] ?: "NULL" }

        fun canonical(value: Any?): String? = when (value) {
            null -> null
            is BigDecimal -> value.stripTrailingZeros().toPlainString()
            is Double -> BigDecimal.valueOf(value).stripTrailingZeros().toPlainString()
            is Float -> BigDecimal.valueOf(value.toDouble()).stripTrailingZeros().toPlainString()
            is Number -> value.toString()
            is OffsetDateTime -> value.toInstant().truncatedTo(ChronoUnit.MICROS).toString()
            is java.sql.Timestamp -> value.toInstant().truncatedTo(ChronoUnit.MICROS).toString()
            else -> value.toString()
        }

        /** Numeric keys in numeric order, others as text. */
        val KeyOrder: Comparator<String> = Comparator { a, b ->
            val x = a.toLongOrNull()
            val y = b.toLongOrNull()
            if (x != null && y != null) x.compareTo(y) else a.compareTo(b)
        }
    }
}

object ParityReport {
    fun render(results: List<TableParity>, limit: Int = 50): String = buildString {
        for (r in results) {
            append("${r.table}: source ${r.sourceRows} row(s), warehouse ${r.warehouseRows} row(s)")
            append(if (r.clean) ": OK\n" else ": DRIFT\n")
            fun list(label: String, keys: List<String>) {
                if (keys.isEmpty()) return
                append("  ${keys.size} $label: ")
                append(keys.take(limit).joinToString(", "))
                if (keys.size > limit) append(", ... (${keys.size - limit} more)")
                append('\n')
            }
            list("row(s) at the source not in the warehouse", r.missingInWarehouse)
            list("row(s) in the warehouse not at the source", r.notAtSource)
            if (r.mismatches.isNotEmpty()) {
                append("  ${r.mismatches.size} value(s) differ:\n")
                for (m in r.mismatches.take(limit)) append("    ${r.table}[${m.key}].${m.column}: source ${m.source}, warehouse ${m.warehouse}\n")
                if (r.mismatches.size > limit) append("    ... (${r.mismatches.size - limit} more)\n")
            }
        }
    }
}
