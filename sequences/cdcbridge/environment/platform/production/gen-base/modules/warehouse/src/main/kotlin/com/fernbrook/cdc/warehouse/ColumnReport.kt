package com.fernbrook.cdc.warehouse

/** One column of a warehouse table or view, with what the tree says about it. */
data class WarehouseColumn(
    val position: Int,
    val name: String,
    val type: String,
    val nullable: Boolean,
    val default: String?,
    val inKey: Boolean,
    val meaning: String?,
    val personal: Boolean,
    val decision: String?,
) {
    val bookkeeping: Boolean get() = ColumnReport.isBookkeeping(name)
}

/**
 * `cdcctl wh columns <schema.table>`: a table's columns as the warehouse has them (DuckDB type,
 * nullability, default, primary key), next to the catalog's meaning and, for `raw` and `hist`
 * tables, the table policy's decision for the column (passed in by the caller, which owns the
 * policy: [decisions] maps a tables.yaml entry and a column to `allow`, `hash (email)`, ...).
 *
 * For a replicated table the report also lines up `raw.<t>` with `hist.<t>_changes` (ADR 0009:
 * history holds the new tuple's columns, masked as in raw): a column one has and the other lacks
 * is a migration that changed one side only.
 */
class ColumnReport(
    private val reader: WarehouseReader,
    private val catalog: CatalogDocs,
    private val decisions: (table: String, column: String) -> String? = { _, _ -> null },
) {
    data class Report(
        val schema: String,
        val table: String,
        val kind: WarehouseTable.Kind,
        val columns: List<WarehouseColumn>,
        val counterpart: String?,
        val onlyHere: List<String>,
        val onlyInCounterpart: List<String>,
        val undocumented: List<String>,
    )

    fun report(qualifiedName: String): Report {
        val (schema, table) = SqlText.parseQualified(qualifiedName, defaultSchema = "raw")
        val kind = kindOf(schema, table) ?: throw IllegalArgumentException("no table or view $schema.$table in the warehouse (`cdcctl wh tables`)")
        val raw = columnsOf(schema, table)
        val key = primaryKey(schema, table)
        val entry = catalog.table("$schema.$table")
        val policyTable = policyTable(schema, table)
        val columns = raw.mapIndexed { i, c ->
            WarehouseColumn(
                i + 1, c.name, c.type, c.nullable, c.default, c.name in key,
                entry?.meaning(c.name), entry?.personal?.contains(c.name) == true,
                if (policyTable != null && !c.name.startsWith("_")) decisions(policyTable, c.name) else null,
            )
        }
        val counterpart = counterpartOf(schema, table)?.takeIf { (s, t) -> kindOf(s, t) != null }
        val (onlyHere, onlyThere) = if (counterpart == null) emptyList<String>() to emptyList() else {
            val here = raw.map { it.name }.filterNot { isBookkeeping(it) }
            val there = columnsOf(counterpart.first, counterpart.second).map { it.name }.filterNot { isBookkeeping(it) }
            here.filter { it !in there } to there.filter { it !in here }
        }
        val undocumented = if (kind == WarehouseTable.Kind.VIEW) emptyList() else catalog.undocumented("$schema.$table", raw.map { it.name })
        return Report(schema, table, kind, columns, counterpart?.let { "${it.first}.${it.second}" }, onlyHere, onlyThere, undocumented)
    }

    private data class RawColumn(val name: String, val type: String, val nullable: Boolean, val default: String?)

    private fun columnsOf(schema: String, table: String): List<RawColumn> = reader.read(
        "SELECT column_name, data_type, is_nullable, column_default FROM duckdb_columns() " +
            "WHERE database_name = current_database() AND schema_name = ${SqlText.literal(schema)} " +
            "AND table_name = ${SqlText.literal(table)} ORDER BY column_index",
    ).rows.map { RawColumn(it[0]!!, it[1]!!, it[2] == "true", it[3]) }

    private fun kindOf(schema: String, table: String): WarehouseTable.Kind? {
        val r = reader.read(
            "SELECT 'table' FROM duckdb_tables() WHERE database_name = current_database() AND schema_name = ${SqlText.literal(schema)} AND table_name = ${SqlText.literal(table)} " +
                "UNION ALL SELECT 'view' FROM duckdb_views() WHERE database_name = current_database() AND schema_name = ${SqlText.literal(schema)} AND view_name = ${SqlText.literal(table)}",
        ).single()
        return when (r) {
            "table" -> WarehouseTable.Kind.TABLE
            "view" -> WarehouseTable.Kind.VIEW
            else -> null
        }
    }

    private fun primaryKey(schema: String, table: String): Set<String> {
        val text = reader.read(
            "SELECT constraint_column_names FROM duckdb_constraints() WHERE database_name = current_database() " +
                "AND schema_name = ${SqlText.literal(schema)} AND table_name = ${SqlText.literal(table)} AND constraint_type = 'PRIMARY KEY'",
        ).single() ?: return emptySet()
        return ListText.parse(text).toSet()
    }

    /** The tables.yaml entry a raw or hist table belongs to (by the layout of ADR 0002 and 0009). */
    private fun policyTable(schema: String, table: String): String? = when {
        schema == "raw" -> table
        schema == "hist" && table.endsWith(HIST_SUFFIX) -> table.removeSuffix(HIST_SUFFIX)
        else -> null
    }

    private fun counterpartOf(schema: String, table: String): Pair<String, String>? = when {
        schema == "raw" -> "hist" to table + HIST_SUFFIX
        schema == "hist" && table.endsWith(HIST_SUFFIX) -> "raw" to table.removeSuffix(HIST_SUFFIX)
        else -> null
    }

    companion object {
        const val HIST_SUFFIX = "_changes"

        /**
         * The bridge's own columns: `_cdc_*` (ADR 0002), `_old_key` (ADR 0009), and any later one,
         * which by the same convention starts with an underscore (no shop column does). They are
         * left out of the raw/history comparison, which is about the shop's columns.
         */
        fun isBookkeeping(name: String): Boolean = name.startsWith("_")
    }
}

/** DuckDB's text for a `VARCHAR[]` (`[a, b]`), as `getString` gives it. Names here never hold a comma. */
object ListText {
    fun parse(text: String): List<String> {
        val t = text.trim()
        require(t.startsWith("[") && t.endsWith("]")) { "not a list: $text" }
        val inner = t.substring(1, t.length - 1).trim()
        if (inner.isEmpty()) return emptyList()
        return inner.split(',').map { it.trim().removeSurrounding("'").removeSurrounding("\"") }
    }
}

object ColumnReportText {
    fun render(r: ColumnReport.Report, layout: ResultText.Layout = ResultText.Layout.GRID): String {
        val hasPolicy = r.columns.any { it.decision != null }
        val header = buildList {
            add("#"); add("column"); add("type"); add("null"); add("default"); add("notes")
            if (hasPolicy) add("policy")
            add("meaning")
        }
        val rows = r.columns.map { c ->
            val notes = buildList {
                if (c.inKey) add("key")
                if (c.personal) add("personal")
                if (c.bookkeeping) add("bookkeeping")
                if (c.name in r.undocumented) add("not in catalog")
            }.joinToString(",")
            buildList {
                add(c.position.toString()); add(c.name); add(c.type); add(if (c.nullable) "yes" else "no"); add(c.default)
                add(notes.ifEmpty { null })
                if (hasPolicy) add(c.decision)
                add(c.meaning)
            }
        }
        val sb = StringBuilder()
        if (layout != ResultText.Layout.TSV) sb.append("${r.schema}.${r.table} (${r.kind.name.lowercase()}, ${r.columns.size} columns)\n")
        sb.append(ResultText(layout, maxWidth = 60).render(ResultTable(header, rows)))
        if (layout == ResultText.Layout.TSV) return sb.toString()
        if (r.counterpart != null) {
            if (r.onlyHere.isEmpty() && r.onlyInCounterpart.isEmpty()) {
                sb.append("\nsame columns as ${r.counterpart} (bookkeeping aside)\n")
            } else {
                sb.append('\n')
                if (r.onlyHere.isNotEmpty()) sb.append("not in ${r.counterpart}: ${r.onlyHere.joinToString(", ")}\n")
                if (r.onlyInCounterpart.isNotEmpty()) sb.append("only in ${r.counterpart}: ${r.onlyInCounterpart.joinToString(", ")}\n")
            }
        }
        if (r.kind == WarehouseTable.Kind.VIEW) sb.append("a view: its columns are its SQL's; the catalog documents the view as a whole\n")
        return sb.toString()
    }
}
