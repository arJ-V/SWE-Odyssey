package com.fernbrook.cdc.apply

import com.fernbrook.cdc.warehouse.Warehouse

/** The `raw` and `hist` shape of one replicated table, read from the warehouse's catalog. */
class TableShape(val table: String, val rawColumns: LinkedHashMap<String, String>, val histColumns: LinkedHashMap<String, String>) {
    val rawName: String get() = "raw.$table"
    val histName: String get() = "hist.${table}_changes"

    companion object {
        val BOOKKEEPING = setOf("_cdc_lsn", "_cdc_op", "_cdc_commit_ts", "_cdc_synced_at", "_cdc_seq", "_old_key")
    }

    /** Source columns `raw` keeps (bookkeeping excluded). */
    val dataColumns: List<String> get() = rawColumns.keys.filter { it !in BOOKKEEPING }
}

class WarehouseTables(private val warehouse: Warehouse) {
    private val shapes = HashMap<String, TableShape>()

    fun shape(table: String): TableShape = shapes.getOrPut(table) {
        val raw = warehouse.columns("raw", table)
        require(raw.isNotEmpty()) { "raw.$table does not exist in the warehouse (missing migration?)" }
        TableShape(table, raw, warehouse.columns("hist", "${table}_changes"))
    }

    fun forget() = shapes.clear()
}
