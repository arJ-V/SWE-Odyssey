package com.fernbrook.cdc.apply

import com.fernbrook.cdc.warehouse.Warehouse
import java.nio.file.Files
import java.nio.file.Path

/**
 * Set-based writes for snapshot reads (bootstrap, resync, backfills): rows a table's snapshot
 * produces are staged and written with one guarded UPDATE, one INSERT of the keys the table does
 * not have, and one INSERT into history, instead of statements row by row (DuckDB runs about a
 * thousand single-row statements a second). The values and the rules are the applier's own: the
 * same text values cast to the same types, the same LSN guard (ADR 0002).
 */
class BulkLoader(private val warehouse: Warehouse) {
    private class Batch(
        val target: String,
        val columns: List<String>,
        val types: List<String>,
        val key: List<String>?,
        val insertMissing: Boolean,
        val rows: MutableList<List<String?>> = ArrayList(),
    )

    private val batches = LinkedHashMap<String, Batch>()

    val isEmpty: Boolean get() = batches.isEmpty()

    /** A row to merge into [target] by [key] (columns include `_cdc_lsn`); see [flush]. */
    fun stageMerge(target: String, columns: List<String>, types: List<String>, key: List<String>, row: List<String?>,
                   insertMissing: Boolean = true) {
        batches.getOrPut("merge:$target:${columns.joinToString(",")}:$insertMissing") {
            Batch(target, columns, types, key, insertMissing)
        }.rows += row
    }

    /** A row to append to [target]. */
    fun stageInsert(target: String, columns: List<String>, types: List<String>, row: List<String?>) {
        batches.getOrPut("insert:$target:${columns.joinToString(",")}") { Batch(target, columns, types, null, true) }.rows += row
    }

    /** Writes every staged row; the caller holds the warehouse transaction. */
    fun flush() {
        for (b in batches.values) {
            val csv = Files.createTempFile("cdc-bulk-", ".csv")
            try {
                write(csv, b.rows)
                warehouse.execute(
                    "CREATE OR REPLACE TEMP TABLE cdc_bulk AS SELECT * FROM read_csv('${csv.toString().replace("'", "''")}', " +
                        "header = false, all_varchar = true, nullstr = '\\N', quote = '\"', escape = '\"', " +
                        "columns = {${b.columns.indices.joinToString(", ") { "'c$it': 'VARCHAR'" }}})"
                )
                fun cast(i: Int) = "CAST(s.c$i AS ${b.types[i]})"
                if (b.key == null) {
                    warehouse.execute(
                        "INSERT INTO ${b.target} (${b.columns.joinToString(", ") { "\"$it\"" }}) " +
                            "SELECT ${b.columns.indices.joinToString(", ") { cast(it) }} FROM cdc_bulk s"
                    )
                } else {
                    val idx = b.columns.withIndex().associate { (i, c) -> c to i }
                    val keyMatch = b.key.joinToString(" AND ") { "t.\"$it\" = ${cast(idx.getValue(it))}" }
                    val set = b.columns.filter { it !in b.key }.joinToString(", ") { "\"$it\" = ${cast(idx.getValue(it))}" }
                    warehouse.execute(
                        "UPDATE ${b.target} AS t SET $set FROM cdc_bulk s WHERE $keyMatch " +
                            "AND (t._cdc_lsn IS NULL OR t._cdc_lsn < ${cast(idx.getValue("_cdc_lsn"))})"
                    )
                    if (b.insertMissing) {
                        warehouse.execute(
                            "INSERT INTO ${b.target} (${b.columns.joinToString(", ") { "\"$it\"" }}) " +
                                "SELECT ${b.columns.indices.joinToString(", ") { cast(it) }} FROM cdc_bulk s " +
                                "WHERE NOT EXISTS (SELECT 1 FROM ${b.target} t WHERE $keyMatch)"
                        )
                    }
                }
                warehouse.execute("DROP TABLE cdc_bulk")
            } finally {
                Files.deleteIfExists(csv)
            }
        }
        batches.clear()
    }

    private fun write(path: Path, rows: List<List<String?>>) {
        Files.newBufferedWriter(path).use { w ->
            for (r in rows) {
                w.write(r.joinToString(",") { v -> if (v == null) "\\N" else "\"" + v.replace("\"", "\"\"") + "\"" })
                w.write("\n")
            }
        }
    }
}
