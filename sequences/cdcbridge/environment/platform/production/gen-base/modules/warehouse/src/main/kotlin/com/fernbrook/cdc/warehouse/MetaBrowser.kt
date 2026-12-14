package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.core.Lsn

/**
 * `cdcctl meta`: a read-only browser for the bridge's bookkeeping schema, `meta` (catalog.yaml
 * documents each table). Marts never read `meta` (conventions); people do, when a position, a
 * batch or a ledger row is the question, and `wh query` makes them write the same SELECT, LIMIT
 * and paging clause each time.
 *
 * - [tables] lists the `meta` tables with their row counts, keys and catalog descriptions.
 * - [page] reads one page of a table in its key order, a page at a time: `--after` takes the
 *   last key of the page before (keyset paging, so a page is the same whatever was appended
 *   since), and tables without a key page by offset. Equality filters (`--where column=value`)
 *   compare the column's text, as `wh history` does with keys.
 *
 * LSN columns (BIGINT, named `*_lsn`) print as `X/Y`, the house's way (conventions); `--raw` keeps
 * the stored number. Nothing here computes over the rows: a page is the rows, in order.
 */
class MetaBrowser(private val reader: WarehouseReader, private val catalog: CatalogDocs) {

    data class MetaTable(val name: String, val rows: Long, val key: List<String>, val description: String?)

    data class Column(val name: String, val type: String)

    data class Request(
        val table: String,
        val where: List<Pair<String, String>> = emptyList(),
        val after: List<String>? = null,
        val offset: Long = 0,
        val limit: Int = DEFAULT_LIMIT,
    ) {
        init {
            require(limit in 1..MAX_LIMIT) { "--limit must be between 1 and $MAX_LIMIT" }
            require(offset >= 0) { "--offset must not be negative" }
            require(after == null || offset == 0L) { "--after and --offset do not go together" }
        }
    }

    data class Page(
        val table: String,
        val columns: List<Column>,
        val key: List<String>,
        val rows: ResultTable,
        val matching: Long,
        val before: Long,
        val nextAfter: List<String>?,
        val nextOffset: Long?,
    )

    fun tables(): List<MetaTable> {
        val listed = reader.read(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = current_database() AND schema_name = 'meta' ORDER BY table_name",
        ).rows.map { it[0]!! }
        if (listed.isEmpty()) return emptyList()
        val counts = reader.read(listed.joinToString(" UNION ALL ") {
            "SELECT ${SqlText.literal(it)} AS t, count(*) AS n FROM meta.${SqlText.ident(it)}"
        }).rows.associate { it[0]!! to it[1]!!.toLong() }
        return listed.map { t ->
            MetaTable(t, counts[t] ?: 0, key(t), catalog.table("meta.$t")?.description)
        }
    }

    fun page(request: Request): Page {
        val table = request.table.removePrefix("meta.")
        val columns = columns(table)
        require(columns.isNotEmpty()) { "no table meta.$table (`cdcctl meta` lists them)" }
        val byName = columns.associateBy { it.name }
        val key = key(table)
        val filters = request.where.map { (c, v) ->
            require(c in byName) { "meta.$table has no column '$c' (${columns.joinToString(", ") { it.name }})" }
            "CAST(${SqlText.ident(c)} AS VARCHAR) = ${SqlText.literal(v)}"
        }
        val keyed = key.isNotEmpty()
        val afterClause = request.after?.let { values ->
            require(keyed) { "meta.$table has no key to page by; use --offset" }
            require(values.size == key.size) { "meta.$table is keyed by ${key.joinToString(", ")}: give --after as ${key.joinToString("|")}" }
            keysetAfter(key.map { byName.getValue(it) }, values)
        }
        val from = "meta.${SqlText.ident(table)}"
        val baseWhere = filters.joinToString(" AND ")
        val where = listOfNotNull(baseWhere.ifEmpty { null }, afterClause).joinToString(" AND ")
        val order = if (keyed) key.joinToString(", ") { SqlText.ident(it) } else columns.joinToString(", ") { SqlText.ident(it.name) }
        val sql = "SELECT * FROM $from" + (if (where.isEmpty()) "" else " WHERE $where") +
            " ORDER BY $order LIMIT ${request.limit + 1}" + (if (request.offset > 0) " OFFSET ${request.offset}" else "")
        val read = reader.read(sql)
        val hasMore = read.rows.size > request.limit
        val rows = ResultTable(read.columns, read.rows.take(request.limit))
        val matching = reader.scalar("SELECT count(*) FROM $from" + (if (baseWhere.isEmpty()) "" else " WHERE $baseWhere"))!!.toLong()
        val before = when {
            afterClause != null -> reader.scalar(
                "SELECT count(*) FROM $from WHERE " + listOfNotNull(baseWhere.ifEmpty { null }, "NOT ($afterClause)").joinToString(" AND "),
            )!!.toLong()
            else -> request.offset
        }
        val last = rows.rows.lastOrNull()
        return Page(
            table, columns, key, rows, matching, before,
            nextAfter = if (hasMore && keyed && last != null) key.map { last[rows.index(it)] ?: "" } else null,
            nextOffset = if (hasMore && !keyed) request.offset + request.limit else null,
        )
    }

    private fun columns(table: String): List<Column> = reader.read(
        "SELECT column_name, data_type FROM duckdb_columns() WHERE database_name = current_database() " +
            "AND schema_name = 'meta' AND table_name = ${SqlText.literal(table)} ORDER BY column_index",
    ).rows.map { Column(it[0]!!, it[1]!!) }

    private fun key(table: String): List<String> = reader.read(
        "SELECT constraint_column_names FROM duckdb_constraints() WHERE database_name = current_database() " +
            "AND schema_name = 'meta' AND table_name = ${SqlText.literal(table)} AND constraint_type = 'PRIMARY KEY'",
    ).single()?.let { ListText.parse(it) } ?: emptyList()

    /** `k1 > v1 OR (k1 = v1 AND k2 > v2) ...`, each value cast to its column's type. */
    private fun keysetAfter(key: List<Column>, values: List<String>): String {
        val typed = key.zip(values).map { (c, v) -> SqlText.ident(c.name) to "CAST(${SqlText.literal(v)} AS ${c.type})" }
        val terms = typed.indices.map { i ->
            (typed.take(i).map { (c, v) -> "$c = $v" } + "${typed[i].first} > ${typed[i].second}").joinToString(" AND ")
        }
        return terms.joinToString(" OR ", "(", ")") { "($it)" }
    }

    companion object {
        const val DEFAULT_LIMIT = 20
        const val MAX_LIMIT = 1000

        /** `column=value` as given on the command line. */
        fun parseFilter(text: String): Pair<String, String> {
            val i = text.indexOf('=')
            require(i > 0) { "a filter is column=value, not '$text'" }
            return text.substring(0, i).trim() to text.substring(i + 1)
        }

        /** LSN columns as `X/Y`: BIGINT columns whose name ends in `_lsn`. */
        fun lsnFormat(columns: List<Column>): ResultText.CellFormat {
            val lsn = columns.filter { it.name.endsWith("_lsn") && it.type == "BIGINT" }.map { it.name }.toSet()
            return ResultText.CellFormat { c, v -> if (c in lsn && v != null) v.toLongOrNull()?.let { Lsn(it).toString() } ?: v else v }
        }
    }
}

object MetaBrowserText {
    fun renderTables(tables: List<MetaBrowser.MetaTable>, via: String): String {
        val t = ResultTable(
            listOf("table", "rows", "key", "description"),
            tables.map { listOf("meta.${it.name}", it.rows.toString(), it.key.joinToString(", ").ifEmpty { null }, it.description) },
        )
        return ResultText().render(t) + "($via; `cdcctl meta show <table>` pages through one)\n"
    }

    fun renderPage(page: MetaBrowser.Page, layout: ResultText.Layout, rawLsn: Boolean, via: String): String {
        val format = if (rawLsn) ResultText.CellFormat { _, v -> v } else MetaBrowser.lsnFormat(page.columns)
        val sb = StringBuilder(ResultText(layout).render(page.rows, format))
        if (layout == ResultText.Layout.TSV) return sb.toString()
        val n = page.rows.rows.size
        val range = if (n == 0) "no rows" else "rows ${ResultText.grouped(page.before + 1)}-${ResultText.grouped(page.before + n)}"
        sb.append("($range of ${ResultText.grouped(page.matching)} in meta.${page.table}")
        if (page.key.isNotEmpty()) sb.append(", by ${page.key.joinToString(", ")}")
        sb.append("; $via)\n")
        page.nextAfter?.let { sb.append("next page: --after ${it.joinToString("|")}\n") }
        page.nextOffset?.let { sb.append("next page: --offset $it\n") }
        return sb.toString()
    }
}
