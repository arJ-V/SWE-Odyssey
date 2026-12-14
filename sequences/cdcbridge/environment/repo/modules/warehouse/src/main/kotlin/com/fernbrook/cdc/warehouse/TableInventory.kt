package com.fernbrook.cdc.warehouse

/** A table or view of the warehouse, as `cdcctl wh tables` lists it. */
data class WarehouseTable(
    val schema: String,
    val name: String,
    val kind: Kind,
    val estimatedRows: Long?,
    val exactRows: Long?,
    val columns: Int,
    val hasKey: Boolean,
    val owner: String?,
    val documented: Boolean,
) {
    enum class Kind { TABLE, VIEW }

    val qualifiedName: String get() = "$schema.$name"
}

/**
 * `cdcctl wh tables`: every table and view of the warehouse with its size and its catalog entry.
 * Row counts are DuckDB's estimates (`duckdb_tables().estimated_size`: exact for a table nobody
 * has deleted from since its last checkpoint, high by the deleted rows otherwise); [Filter.exact]
 * counts instead, in one statement over every listed table. Views are not counted: a mart's count
 * is the cost of running the mart.
 *
 * The list also names catalog entries the warehouse lacks. In a working tree that is a migration
 * not yet deployed; in a copy of production, a table the tree documents but production never got.
 */
class TableInventory(private val reader: WarehouseReader, private val catalog: CatalogDocs) {

    data class Filter(
        val schemas: Set<String> = emptySet(),
        val like: String? = null,
        val undocumentedOnly: Boolean = false,
        val exact: Boolean = false,
    ) {
        fun admits(schema: String, name: String): Boolean =
            (schemas.isEmpty() || schema in schemas) && (like == null || Like.matches(like, "$schema.$name") || Like.matches(like, name))
    }

    data class Inventory(val tables: List<WarehouseTable>, val notInWarehouse: List<String>, val via: String) {
        fun bySchema(): Map<String, List<WarehouseTable>> = tables.groupBy { it.schema }.toSortedMap()
    }

    fun list(filter: Filter = Filter()): Inventory {
        val listed = reader.read(LIST_SQL).rows.mapNotNull { r ->
            val schema = r[0]!!
            val name = r[1]!!
            if (schema in SYSTEM_SCHEMAS || !filter.admits(schema, name)) return@mapNotNull null
            val entry = catalog.table("$schema.$name")
            WarehouseTable(
                schema, name,
                if (r[2] == "view") WarehouseTable.Kind.VIEW else WarehouseTable.Kind.TABLE,
                r[3]?.toLongOrNull(), null, r[4]?.toIntOrNull() ?: 0, r[5] == "true",
                entry?.owner, entry != null,
            )
        }
        val counted = if (filter.exact) withExactCounts(listed) else listed
        val shown = if (filter.undocumentedOnly) counted.filter { !it.documented } else counted
        val present = listed.map { it.qualifiedName }.toSet()
        val missing = catalog.names.filter { n ->
            n !in present && filter.admits(n.substringBefore('.'), n.substringAfter('.'))
        }.sorted()
        return Inventory(shown, if (filter.undocumentedOnly) emptyList() else missing, reader.via)
    }

    private fun withExactCounts(tables: List<WarehouseTable>): List<WarehouseTable> {
        val counted = tables.filter { it.kind == WarehouseTable.Kind.TABLE }
        if (counted.isEmpty()) return tables
        val sql = counted.joinToString(" UNION ALL ") {
            "SELECT ${SqlText.literal(it.qualifiedName)} AS t, count(*) AS n FROM ${SqlText.qualified(it.schema, it.name)}"
        }
        val counts = reader.read(sql).rows.associate { it[0]!! to it[1]!!.toLong() }
        return tables.map { t -> counts[t.qualifiedName]?.let { t.copy(exactRows = it) } ?: t }
    }

    companion object {
        /** Schemas DuckDB keeps for itself; never the warehouse's. */
        val SYSTEM_SCHEMAS = setOf("information_schema", "pg_catalog")

        val LIST_SQL = """
            SELECT schema_name, table_name, 'table' AS kind, estimated_size, column_count, has_primary_key
            FROM duckdb_tables() WHERE database_name = current_database() AND NOT internal AND NOT temporary
            UNION ALL
            SELECT schema_name, view_name, 'view', NULL, column_count, false
            FROM duckdb_views() WHERE database_name = current_database() AND NOT internal AND NOT temporary
            ORDER BY 1, 2
        """.trimIndent()
    }
}

/** SQL LIKE (`%`, `_`) for names, case-sensitive like DuckDB's. */
object Like {
    fun matches(pattern: String, text: String): Boolean {
        val regex = buildString {
            for (c in pattern) when (c) {
                '%' -> append(".*")
                '_' -> append('.')
                else -> append(Regex.escape(c.toString()))
            }
        }
        return Regex(regex).matches(text)
    }
}

object InventoryText {
    fun render(inv: TableInventory.Inventory, layout: ResultText.Layout = ResultText.Layout.GRID): String {
        val exact = inv.tables.any { it.exactRows != null }
        val table = ResultTable(
            listOf("table", "kind", if (exact) "rows" else "rows (est.)", "columns", "key", "owner"),
            inv.tables.map { t ->
                listOf(
                    t.qualifiedName,
                    t.kind.name.lowercase(),
                    when (t.kind) {
                        WarehouseTable.Kind.VIEW -> null
                        WarehouseTable.Kind.TABLE -> (t.exactRows ?: t.estimatedRows)?.toString()
                    },
                    t.columns.toString(),
                    if (t.kind == WarehouseTable.Kind.VIEW) null else if (t.hasKey) "yes" else "no",
                    t.owner ?: if (t.documented) "-" else "NOT IN CATALOG",
                )
            },
        )
        val sb = StringBuilder(ResultText(layout).render(table))
        if (layout == ResultText.Layout.TSV) return sb.toString()
        sb.append('\n')
        for ((schema, tables) in inv.bySchema()) {
            val t = tables.count { it.kind == WarehouseTable.Kind.TABLE }
            val v = tables.size - t
            val rows = tables.sumOf { it.exactRows ?: it.estimatedRows ?: 0L }
            sb.append("$schema: $t table(s), $v view(s)")
            if (t > 0) sb.append(", ${if (exact) "" else "~"}${ResultText.grouped(rows)} row(s)")
            sb.append('\n')
        }
        val undocumented = inv.tables.count { !it.documented }
        if (undocumented > 0) sb.append("$undocumented table(s) not in ${CatalogDocs.PATH} (cdc-gate G5 fails a change that adds one)\n")
        if (inv.notInWarehouse.isNotEmpty()) {
            sb.append("in the catalog, not in this warehouse: ${inv.notInWarehouse.joinToString(", ")}\n")
        }
        sb.append("(${inv.via})\n")
        return sb.toString()
    }
}
