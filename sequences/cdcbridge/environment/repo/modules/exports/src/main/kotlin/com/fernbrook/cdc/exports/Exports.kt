package com.fernbrook.cdc.exports

import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import com.fernbrook.cdc.warehouse.Warehouse
import java.nio.file.Files
import java.nio.file.Path
import java.time.LocalDate

data class ExportDefinition(val name: String, val description: String, val query: String, val owner: String)

/**
 * Exports built from the marts (`resources/exports/<name>.yaml`): a query with an optional
 * `:date` parameter (the business date asked for), written as CSV with a header line.
 */
object Exports {
    fun definitions(): List<ExportDefinition> {
        val index = resource("exports/index.txt") ?: return emptyList()
        return index.lines().map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") }.map { load(it) }
    }

    fun load(name: String): ExportDefinition {
        val text = resource("exports/$name.yaml") ?: throw IllegalArgumentException("no export named '$name'")
        @Suppress("UNCHECKED_CAST")
        val view = YamlView("exports/$name.yaml", YamlDocs.parse(text) as Map<String, Any?>)
        return ExportDefinition(name, view.stringOrNull("description") ?: "", view.string("query"), view.stringOrNull("owner") ?: "")
    }

    /** Checks that every definition parses and its query plans against the warehouse. */
    fun validate(warehouse: Warehouse): Int {
        val defs = definitions()
        for (d in defs) {
            val sql = bind(d.query, LocalDate.of(2026, 1, 1))
            try {
                warehouse.connection.createStatement().use { it.execute("EXPLAIN $sql") }
            } catch (e: Exception) {
                throw IllegalStateException("exports/${d.name}.yaml: ${e.message?.lineSequence()?.first()}", e)
            }
        }
        return defs.size
    }

    fun write(warehouse: Warehouse, name: String, date: LocalDate, out: Path): Int {
        val d = load(name)
        Files.createDirectories(out.toAbsolutePath().parent)
        var rows = 0
        Files.newBufferedWriter(out).use { w ->
            warehouse.connection.createStatement().use { st ->
                st.executeQuery(bind(d.query, date)).use { rs ->
                    val md = rs.metaData
                    w.write((1..md.columnCount).joinToString(",") { csv(md.getColumnLabel(it)) }); w.newLine()
                    while (rs.next()) {
                        w.write((1..md.columnCount).joinToString(",") { csv(rs.getString(it)) }); w.newLine()
                        rows++
                    }
                }
            }
        }
        return rows
    }

    private fun bind(query: String, date: LocalDate): String = query.replace(":date", "DATE '$date'")

    private fun csv(v: String?): String = when {
        v == null -> ""
        v.any { it == ',' || it == '"' || it == '\n' } -> "\"" + v.replace("\"", "\"\"") + "\""
        else -> v
    }

    private fun resource(path: String): String? =
        Exports::class.java.classLoader.getResourceAsStream(path)?.use { it.readBytes().toString(Charsets.UTF_8) }
}
