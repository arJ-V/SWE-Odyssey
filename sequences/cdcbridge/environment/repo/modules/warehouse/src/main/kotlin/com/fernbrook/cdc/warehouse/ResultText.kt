package com.fernbrook.cdc.warehouse

/**
 * How the read-only warehouse tools print rows. Three layouts:
 *
 * - [Layout.GRID]: aligned columns under a header and a rule, numbers right-aligned, wide cells
 *   cut at [maxWidth] with `~` (the whole value is one `--vertical` or `--tsv` away), NULL as an
 *   empty cell marked `∅` so it is never mistaken for an empty string;
 * - [Layout.VERTICAL]: one `column | value` line per cell and a `-[ RECORD n ]-` line per row, for
 *   wide tables (psql's `\x`);
 * - [Layout.TSV]: the text `cdcctl wh query` prints (header, tab-separated, NULL as `NULL`), for
 *   scripts.
 *
 * Output is deterministic and carries no trailing blanks, so it diffs cleanly.
 */
class ResultText(private val layout: Layout = Layout.GRID, private val maxWidth: Int = 48) {
    enum class Layout { GRID, VERTICAL, TSV }

    /** Formats a value for display; tools pass one to print LSN columns as `X/Y`, for example. */
    fun interface CellFormat {
        fun format(column: String, value: String?): String?
    }

    fun render(table: ResultTable, format: CellFormat = CellFormat { _, v -> v }): String {
        val rows = table.rows.map { r -> r.mapIndexed { i, v -> format.format(table.columns[i], v) } }
        return when (layout) {
            Layout.TSV -> tsv(table.columns, rows)
            Layout.VERTICAL -> vertical(table.columns, rows)
            Layout.GRID -> grid(table.columns, rows)
        }
    }

    private fun tsv(columns: List<String>, rows: List<List<String?>>): String {
        val sb = StringBuilder(columns.joinToString("\t")).append('\n')
        for (r in rows) sb.append(r.joinToString("\t") { it ?: "NULL" }).append('\n')
        return sb.toString()
    }

    private fun vertical(columns: List<String>, rows: List<List<String?>>): String {
        if (rows.isEmpty()) return "(no rows)\n"
        val nameWidth = columns.maxOf { it.length }
        val sb = StringBuilder()
        rows.forEachIndexed { n, r ->
            sb.append("-[ RECORD ${n + 1} ]").append("-".repeat((nameWidth - 8).coerceAtLeast(4))).append('\n')
            columns.forEachIndexed { i, c ->
                val value = r[i]?.let { singleLine(it) } ?: NULL_MARK
                sb.append(c.padEnd(nameWidth)).append(" | ").append(value).append('\n')
            }
        }
        return sb.toString().lines().joinToString("\n") { it.trimEnd() }
    }

    private fun grid(columns: List<String>, rows: List<List<String?>>): String {
        val cells = rows.map { r -> r.map { v -> v?.let { cut(singleLine(it)) } } }
        val numeric = columns.indices.map { i -> cells.isNotEmpty() && cells.all { it[i] == null || NUMBER.matches(it[i]!!) } }
        val widths = columns.indices.map { i ->
            maxOf(columns[i].length, cells.maxOfOrNull { (it[i] ?: NULL_MARK).length } ?: 0)
        }
        val sb = StringBuilder()
        fun line(values: List<String>, alignRight: List<Boolean>) {
            val text = values.mapIndexed { i, v ->
                when {
                    i == values.lastIndex && !alignRight[i] -> v
                    alignRight[i] -> v.padStart(widths[i])
                    else -> v.padEnd(widths[i])
                }
            }.joinToString("  ")
            sb.append(text.trimEnd()).append('\n')
        }
        line(columns, columns.map { false })
        sb.append(widths.joinToString("  ") { "-".repeat(it) }).append('\n')
        for (r in cells) line(r.map { it ?: NULL_MARK }, numeric)
        return sb.toString()
    }

    private fun cut(value: String): String = if (value.length <= maxWidth) value else value.take(maxWidth - 1) + "~"

    private fun singleLine(value: String): String =
        if ('\n' in value || '\t' in value || '\r' in value) value.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t") else value

    companion object {
        const val NULL_MARK = "∅"
        private val NUMBER = Regex("-?[0-9]+(\\.[0-9]+)?")

        /** 1204 as `1,204`, whatever the JVM's locale. */
        fun grouped(n: Long): String = String.format(java.util.Locale.ROOT, "%,d", n)

        /** "1 row", "1,204 rows", with the cap noted when the read was truncated. */
        fun footer(table: ResultTable, via: String? = null): String {
            val n = table.rows.size
            val count = grouped(n.toLong()) + if (n == 1) " row" else " rows"
            val cap = if (table.truncated) " (more not shown)" else ""
            return "($count$cap${via?.let { ", $it" } ?: ""})"
        }
    }
}
