package com.fernbrook.cdc.cli

import com.fernbrook.cdc.dq.DataQuality
import com.fernbrook.cdc.dq.RuleCatalog
import com.fernbrook.cdc.dq.RuleReport
import com.fernbrook.cdc.exports.ExportContracts
import com.fernbrook.cdc.marts.MartGraph
import com.fernbrook.cdc.marts.MartGraphText
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.ProgramResult
import com.github.ajalt.clikt.parameters.arguments.argument
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.option
import com.github.ajalt.clikt.parameters.types.int

/*
 * The consumer-side reports: who reads a relation (ADR 0024, 0025, 0026) and the dq report by
 * owning team. They read the release's own marts, exports and rules from the classpath, and the
 * warehouse read-only.
 */

class MartsDepsCommand : CliktCommand(name = "deps") {
    override fun help(context: Context) =
        "Each mart and the relations it reads, in build order (marts/index.txt), and any problem with that order."

    override fun run() {
        val graph = MartGraph.load()
        echo(MartGraphText.deps(graph).trimEnd())
        if (graph.problems().isNotEmpty()) throw ProgramResult(1)
    }
}

class MartsConsumersCommand : CliktCommand(name = "consumers") {
    private val relation by argument(help = "schema.table, e.g. raw.invoices or marts.support_contacts")
    private val column by option("--column", metavar = "C", help = "only readers whose SQL names this column")
    override fun help(context: Context) =
        "Who reads a relation: the marts (directly or through other marts), the exports and the dq rules. " +
            "Run it before changing what a column holds."

    override fun run() {
        val graph = MartGraph.load()
        echo("marts:")
        echo(MartGraphText.consumers(graph, relation, column).trimEnd().prependIndent("  "))
        val exports = ExportContracts.readers(relation, column, graph)
        echo("exports:")
        if (exports.isEmpty()) echo("  no export reads $relation")
        for ((c, how) in exports) echo("  ${c.name}  ($how; owner ${c.owner})")
        val rules = RuleCatalog.on(relation)
        echo("dq rules:")
        if (rules.isEmpty()) echo("  no rule names $relation as its table")
        for (r in rules) echo("  ${r.name}  (${r.severity}; owner ${r.owner ?: RuleCatalog.UNASSIGNED})")
    }
}

/** `dq run`: every rule, or one; exit 1 when an error-severity rule fails or a rule cannot run. */
class DqRunCommand : CliktCommand(name = "run") {
    private val rule by option("--rule")
    private val byOwner by option("--by-owner", help = "group by owning team: failures first, then a count of rules passed (ADR 0026)").flag()
    private val tsv by option("--tsv", help = "one tab-separated line per rule, for scripts").flag()
    override fun help(context: Context) = "Run the data-quality rules; exit 1 if an error-severity rule fails."
    override fun run() {
        val context = Globals.context()
        val results = context.openWarehouse(readOnly = true).use { DataQuality.run(it, rule) }
        when {
            tsv -> echo(RuleReport.tsv(results, RuleCatalog.all().associateBy { it.name }).trimEnd())
            byOwner -> echo(RuleReport.render(results, RuleCatalog.all().associateBy { it.name }).trimEnd())
            else -> for (r in results) {
                val state = when {
                    r.error != null -> "ERROR ${r.error}"
                    r.violations == 0L -> "ok"
                    else -> "${r.violations} violation(s)${if (r.rule.severity == "warn") " (warn)" else ""}"
                }
                echo("${r.rule.name}: $state")
            }
        }
        if (results.any { !it.passed }) throw ProgramResult(1)
    }
}

class DqSampleCommand : CliktCommand(name = "sample") {
    private val rule by argument(help = "rule name (resources/dq/index.txt)")
    private val limit by option("--limit", metavar = "N", help = "rows to print (default 5)").int()
    override fun help(context: Context) = "The first rows a rule finds, with their keys, to start from a row instead of a count."
    override fun run() {
        val r = DataQuality.rules().firstOrNull { it.name == rule } ?: throw CommandFailed("no dq rule '$rule'")
        val context = Globals.context()
        val rows = context.openWarehouse(readOnly = true).use { RuleReport.sample(it, r, limit ?: 5) }
        if (rows.isEmpty()) {
            echo("${r.name}: no violating rows")
            return
        }
        val columns = rows.first().keys.toList()
        echo(columns.joinToString("\t"))
        for (row in rows) echo(columns.joinToString("\t") { c -> row[c]?.toString() ?: "NULL" })
        echo("(${rows.size} row(s) of ${r.name}; first ${limit ?: 5})")
    }
}
