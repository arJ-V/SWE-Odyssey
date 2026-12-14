package com.fernbrook.cdc.cli

import com.fernbrook.cdc.policy.LintRules
import com.fernbrook.cdc.policy.NormalizerCatalogue
import com.fernbrook.cdc.policy.PolicyLint
import com.fernbrook.cdc.policy.SourceColumnShape
import com.fernbrook.cdc.policy.SourceRelationShape
import com.fernbrook.cdc.policy.SourceShapes
import com.fernbrook.cdc.policy.UniqueKeyShape
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.SourceInspector
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.ProgramResult
import com.github.ajalt.clikt.core.subcommands
import com.github.ajalt.clikt.parameters.arguments.argument
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.option

/** `cdcctl policy`: read-only tools for tables.yaml (ADR 0004) and the masking normalizers (ADR 0005). */
class PolicyCommand : CliktCommand(name = "policy") {
    init {
        subcommands(PolicyLintCommand(), PolicyExplainCommand(), PolicyNormalizersCommand())
    }
    override fun help(context: Context) = "Check and describe the table policy (tables.yaml) and the masking normalizers."
    override fun run() = Unit
}

/** The source inspector as the policy's view of source relations; a relation the source lacks is null. */
internal fun sourceShapes(source: Source): SourceShapes {
    val inspector = SourceInspector(source)
    return SourceShapes { name ->
        val r = try {
            inspector.describe(name)
        } catch (e: IllegalArgumentException) {
            return@SourceShapes null
        }
        SourceRelationShape(
            r.qualifiedName, r.kind,
            r.columns.map { SourceColumnShape(it.name, it.typeOid, it.typmod, it.type, it.notNull) },
            r.indexes.filter { it.unique }.map { UniqueKeyShape(it.name, it.primary, it.columns) },
        )
    }
}

/** The source's shapes, or null (with the reason on stderr) when it cannot be reached. */
private fun CliktCommand.reachableSource(offline: Boolean): SourceShapes? {
    if (offline) return null
    val source = Globals.context().source
    return try {
        source.systemIdentifier()
        sourceShapes(source)
    } catch (e: java.sql.SQLException) {
        echo("source not reachable (${e.message?.lineSequence()?.first()}): checking without it", err = true)
        null
    }
}

class PolicyLintCommand : CliktCommand(name = "lint") {
    private val offline by option("--offline", help = "do not read the source; check tables.yaml and the catalog only").flag()
    private val strict by option("--strict", help = "exit 1 on warnings too").flag()
    private val quiet by option("--no-notes", help = "leave out notes (columns not decided, columns kept as text)").flag()
    override fun help(context: Context) =
        "Check tables.yaml on its own, against docs/warehouse/catalog.yaml, and against the source relations it names. " +
            "Reports only: it never edits tables.yaml. `cdcctl policy explain CODE` says what a rule checks."
    override fun run() {
        val root = Globals.context().root
        val report = PolicyLint(root).run(reachableSource(offline))
        echo(report.render(notes = !quiet).trimEnd())
        val code = report.exitCode(strict)
        if (code != 0) throw ProgramResult(code)
    }
}

class PolicyExplainCommand : CliktCommand(name = "explain") {
    private val code by argument(help = "a lint rule code, e.g. P404")
    override fun help(context: Context) = "What a `policy lint` rule checks, and why."
    override fun run() = echo(LintRules.explain(code))
}

class PolicyNormalizersCommand : CliktCommand(name = "normalizers") {
    override fun help(context: Context) =
        "The masking normalizers: what each does, with examples. Which one applies to each mask kind is the warehouse's meta.mask_settings."
    override fun run() = echo(NormalizerCatalogue.render().trimEnd())
}
