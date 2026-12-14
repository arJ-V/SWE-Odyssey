package com.fernbrook.cdc.exports

import com.fernbrook.cdc.marts.MartGraph
import com.fernbrook.cdc.marts.SqlRelations
import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import com.fernbrook.cdc.warehouse.Warehouse
import java.time.LocalDate

/**
 * An export's contract with whoever imports its file: the columns its header promises, in order,
 * and the team that owns it. `columns:` in the definition is optional; an export that declares it
 * is checked against what its query actually returns, so a change to a mart under it (a column
 * renamed, dropped or reordered) fails the build instead of the receiving system's import.
 */
data class ExportContract(
    val name: String,
    val owner: String,
    val columns: List<String>?,
    val query: String,
) {
    /** The relations the query reads (marts, and the raw tables a few exports read directly). */
    val reads: Set<String> get() = SqlRelations.reads(query)
}

/** One way a definition breaks its contract, for `cdcctl verify`'s output and the tests. */
data class ContractProblem(val export: String, val what: String) {
    override fun toString() = "exports/$export.yaml: $what"
}

object ExportContracts {
    /** The owners an export may name: the teams of docs/warehouse/catalog.yaml. */
    val OWNERS = setOf("finance", "support", "legal", "catalogue", "data-platform")

    /** Every listed export's contract, in index order. */
    fun all(): List<ExportContract> = Exports.definitions().map { load(it.name) }

    fun load(name: String): ExportContract {
        val text = resource("exports/$name.yaml") ?: throw IllegalArgumentException("no export named '$name'")
        @Suppress("UNCHECKED_CAST")
        val view = YamlView("exports/$name.yaml", YamlDocs.parse(text) as Map<String, Any?>)
        val columns = if (view.has("columns")) view.strings("columns") else null
        return ExportContract(name, view.stringOrNull("owner") ?: "", columns, view.string("query"))
    }

    /**
     * Runs each contract's query with no rows (`LIMIT 0`, the date bound to a fixed day) and
     * compares the result's column labels with the declared ones. Also: an owner from [OWNERS],
     * and no read of `meta` (exports are for other teams; the bridge's bookkeeping is not theirs).
     */
    fun check(warehouse: Warehouse, contracts: List<ExportContract> = all()): List<ContractProblem> =
        contracts.flatMap { checkOne(warehouse, it) }

    fun checkOne(warehouse: Warehouse, c: ExportContract): List<ContractProblem> {
        val out = ArrayList<ContractProblem>()
        if (c.owner !in OWNERS) out += ContractProblem(c.name, "owner '${c.owner}' is not one of ${OWNERS.sorted().joinToString()}")
        for (r in c.reads.filter { it.startsWith("meta.") }) out += ContractProblem(c.name, "reads $r")
        val actual = try {
            resultColumns(warehouse, c.query)
        } catch (e: Exception) {
            out += ContractProblem(c.name, "query does not run: ${e.message?.lineSequence()?.first()}")
            return out
        }
        val declared = c.columns ?: return out
        if (declared != actual) {
            val missing = declared - actual.toSet()
            val extra = actual - declared.toSet()
            val what = buildList {
                if (missing.isNotEmpty()) add("declared but not returned: ${missing.joinToString()}")
                if (extra.isNotEmpty()) add("returned but not declared: ${extra.joinToString()}")
                if (missing.isEmpty() && extra.isEmpty()) add("columns out of order: returns ${actual.joinToString()}")
            }
            out += ContractProblem(c.name, what.joinToString("; "))
        }
        return out
    }

    /** The column labels [query] returns, without reading a row. */
    fun resultColumns(warehouse: Warehouse, query: String): List<String> {
        val sql = "SELECT * FROM (${query.trim().removeSuffix(";").replace(":date", "DATE '$PROBE_DATE'")}) contract_probe LIMIT 0"
        return warehouse.connection.createStatement().use { st ->
            st.executeQuery(sql).use { rs -> (1..rs.metaData.columnCount).map { rs.metaData.getColumnLabel(it) } }
        }
    }

    /**
     * The exports that depend on [relation] (optionally only those whose query names [column]):
     * those that read it directly, and those that read a mart built on it. With a column, an
     * export reading a downstream mart is listed whether or not it names the column; check those
     * by hand.
     */
    fun readers(relation: String, column: String? = null, graph: MartGraph = MartGraph.load()): List<Pair<ExportContract, String>> {
        val rel = relation.lowercase()
        val viaMarts = graph.consumers(rel, column).associate { "marts.${it.mart}" to it }
        return all().mapNotNull { c ->
            when {
                rel in c.reads && (column == null || SqlRelations.mentions(c.query, column)) -> c to "reads $rel"
                else -> c.reads.firstOrNull { it in viaMarts }?.let { m -> c to "reads $m, built on $rel" }
            }
        }
    }

    private val PROBE_DATE: LocalDate = LocalDate.of(2026, 1, 1)

    private fun resource(path: String): String? =
        ExportContracts::class.java.classLoader.getResourceAsStream(path)?.use { it.readBytes().toString(Charsets.UTF_8) }
}
