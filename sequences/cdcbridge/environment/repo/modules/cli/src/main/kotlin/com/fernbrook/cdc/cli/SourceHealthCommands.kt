package com.fernbrook.cdc.cli

import com.fernbrook.cdc.source.HealthJson
import com.fernbrook.cdc.source.HealthRules
import com.fernbrook.cdc.source.HealthSection
import com.fernbrook.cdc.source.HealthText
import com.fernbrook.cdc.source.PolicyTableRef
import com.fernbrook.cdc.source.SourceHealth
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.ProgramResult
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.multiple
import com.github.ajalt.clikt.parameters.options.option

/**
 * `cdcctl source health` (ADR 0020): the source as the bridge depends on it. Replication settings,
 * every slot's position and retained WAL, the publication against tables.yaml, and replica
 * identities, read from catalog views in one snapshot. It never reads from or moves a slot.
 *
 * Exit codes are `policy lint`'s: 0 clean (notes allowed), 1 on an error, or on a warning with
 * `--strict`.
 */
class SourceHealthCommand : CliktCommand(name = "health") {
    private val json by option("--json", help = "one JSON document instead of text").flag()
    private val strict by option("--strict", help = "exit 1 on warnings too").flag()
    private val quiet by option("--no-notes", help = "leave out notes").flag()
    private val schema by option("--schema", help = "also report the replica identity of every table in this schema")
    private val sections by option("--section", help = "only this part (server, slots, publication, identity, findings); repeatable").multiple()
    private val explain by option("--explain", metavar = "CODE", help = "what a finding's rule checks, and why")

    override fun help(context: Context) =
        "The source as the bridge depends on it: replication settings, every slot's position and retained WAL, the publication " +
            "against tables.yaml, and replica identities. Reads catalogs only; never reads from or moves a slot."

    override fun run() {
        explain?.let { echo(HealthRules.explain(it).trimEnd()); return }
        val context = Globals.context()
        val report = SourceHealth.run(context.source, PolicyTableRef.of(context.policy), schema)
        if (json) {
            echo(HealthJson.render(report).trimEnd())
        } else {
            val chosen = sections.map { HealthSection.parse(it) }.toSet().ifEmpty { HealthSection.entries.toSet() }
            echo(HealthText.render(report, chosen, notes = !quiet).trimEnd())
        }
        val code = report.exitCode(strict)
        if (code != 0) throw ProgramResult(code)
    }
}
