package com.fernbrook.cdc.marts

import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.warehouse.Warehouse
import java.math.BigDecimal

/**
 * A scratch warehouse (the baseline schema and this tree's migrations) with every mart built,
 * for model tests: put rows into `raw`, `hist` or `dump`, query a mart, compare its rows.
 *
 * Rows are maps of column to value; a column a row leaves out is NULL. Values are written as SQL
 * literals and cast by the column's type, so dates and times are strings (`"2025-03-04"`,
 * `"2025-03-04 12:00:00+00"`; times at midday, so no time zone moves them to another day) and
 * amounts are strings or BigDecimals (`"120.00"`), never doubles. [values] returns every value as
 * its text (`getString`), which is how the assertions compare: `"120.00"`, `"2025-03-04"`,
 * `"true"`, `null`.
 *
 * Model tests feed a mart through its real inputs, and through [stub] only where the input mart
 * has tests of its own and the test is about the mart on top: a stub replaces the input view by
 * fixed rows, so the test pins the mart under test and not its inputs.
 */
class MartFixture : AutoCloseable {
    val wh: Warehouse = ScratchWarehouse.create().also { MartBuilder.build(it) }

    /** Inserts [rows] into [table] (`raw.payments`, `hist.payments_changes`, ...). */
    fun insert(table: String, vararg rows: Map<String, Any?>) {
        for (row in rows) {
            val cols = row.keys.joinToString(", ")
            val vals = row.values.joinToString(", ") { literal(it) }
            wh.execute("INSERT INTO $table ($cols) VALUES ($vals)")
        }
    }

    /**
     * A change row for `hist.<table>_changes`: the bookkeeping columns history requires, then
     * [columns]. Positions are made up and only need to be distinct per change.
     */
    fun change(lsn: Long, op: String, vararg columns: Pair<String, Any?>, seq: Int = 0, synced: String? = null): Map<String, Any?> =
        linkedMapOf<String, Any?>("_cdc_lsn" to lsn, "_cdc_seq" to seq, "_cdc_op" to op, "_cdc_synced_at" to synced).apply { putAll(columns) }

    /** Replaces view [view] by fixed rows with [columns] (`name TYPE`), for the rest of the test. */
    fun stub(view: String, columns: List<String>, vararg rows: List<Any?>) {
        val names = columns.map { it.substringBefore(' ') }
        val select = if (rows.isEmpty()) {
            "SELECT " + columns.joinToString(", ") { c -> "CAST(NULL AS ${c.substringAfter(' ')}) AS ${c.substringBefore(' ')}" } + " WHERE false"
        } else {
            rows.joinToString(" UNION ALL ") { r ->
                "SELECT " + r.indices.joinToString(", ") { i -> "CAST(${literal(r[i])} AS ${columns[i].substringAfter(' ')}) AS ${names[i]}" }
            }
        }
        wh.execute("CREATE OR REPLACE VIEW $view AS $select")
    }

    /**
     * Every row of [sql], each value as text. Numbers are written without trailing zeros
     * (`"120.00"` and `120.0` both read `"120"`), so a test states amounts once whatever DECIMAL
     * scale or floating type the mart's arithmetic gives them.
     */
    fun values(sql: String): List<List<String?>> = wh.connection.createStatement().use { st ->
        st.executeQuery(sql).use { rs ->
            val n = rs.metaData.columnCount
            buildList { while (rs.next()) add((1..n).map { number(rs.getString(it)) }) }
        }
    }

    /** The one value [sql] returns, as text. */
    fun one(sql: String): String? = values(sql).single().single()

    override fun close() = wh.close()

    companion object {
        fun row(vararg pairs: Pair<String, Any?>): Map<String, Any?> = linkedMapOf(*pairs)

        private val NUMBER = Regex("""-?\d+(\.\d+)?""")

        fun number(v: String?): String? =
            if (v != null && NUMBER.matches(v)) BigDecimal(v).stripTrailingZeros().toPlainString() else v

        fun literal(v: Any?): String = when (v) {
            null -> "NULL"
            is Number -> if (v is BigDecimal) v.toPlainString() else v.toString()
            is Boolean -> v.toString()
            else -> "'" + v.toString().replace("'", "''") + "'"
        }
    }
}
