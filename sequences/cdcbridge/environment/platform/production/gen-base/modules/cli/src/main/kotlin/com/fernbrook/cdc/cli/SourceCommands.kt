package com.fernbrook.cdc.cli

import com.fernbrook.cdc.core.BeginMessage
import com.fernbrook.cdc.core.CommitMessage
import com.fernbrook.cdc.core.DeleteMessage
import com.fernbrook.cdc.core.InsertMessage
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.RelationCache
import com.fernbrook.cdc.core.RelationMessage
import com.fernbrook.cdc.core.TruncateMessage
import com.fernbrook.cdc.core.TupleDecoder
import com.fernbrook.cdc.core.UpdateMessage
import com.fernbrook.cdc.source.RelationJson
import com.fernbrook.cdc.source.SlotPeek
import com.fernbrook.cdc.source.SourceDescriber
import com.fernbrook.cdc.source.SourceInspector
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.subcommands
import com.github.ajalt.clikt.parameters.arguments.argument
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.option
import com.github.ajalt.clikt.parameters.options.required
import com.github.ajalt.clikt.parameters.types.int

class SourceCommand : CliktCommand(name = "source") {
    init {
        subcommands(SlotsCommand(), PublicationsCommand(), DescribeCommand(), AdminFunctionsCommand(), PeekCommand(), SourceHealthCommand())
    }
    override fun help(context: Context) = "Read-only inspection of the shop database."
    override fun run() = Unit
}

class SlotsCommand : CliktCommand(name = "slots") {
    override fun help(context: Context) = "Replication slots at the source and their positions."
    override fun run() {
        val slots = SourceInspector(Globals.context().source).slots()
        echo("slot\tplugin\tdatabase\tactive\tconfirmed_flush\trestart\twal_status")
        for (s in slots) echo("${s.name}\t${s.plugin}\t${s.database}\t${s.active}\t${s.confirmedFlush ?: "-"}\t${s.restart ?: "-"}\t${s.walStatus ?: "-"}")
    }
}

class PublicationsCommand : CliktCommand(name = "publications") {
    override fun help(context: Context) = "Publications, what they publish, and their tables."
    override fun run() {
        for (p in SourceInspector(Globals.context().source).publications()) {
            echo("${p.name}: publish ${p.publish.joinToString(", ")}; publish_via_partition_root ${p.viaRoot}")
            for (t in p.tables) echo("  $t")
        }
    }
}

class DescribeCommand : CliktCommand(name = "describe") {
    private val relation by argument(help = "schema-qualified relation, e.g. app.invoices")
    private val json by option("--json", help = "the identity reading, eligible and ineligible keys and the publications carrying it, as JSON (ADR 0020)").flag()
    override fun help(context: Context) = "Columns, keys, indexes, replica identity and partitions of a source relation (or a view's definition)."
    override fun run() {
        if (json) {
            echo(RelationJson.render(SourceDescriber(Globals.context().source).describe(relation)).trimEnd())
            return
        }
        val r = SourceInspector(Globals.context().source).describe(relation)
        echo("${r.qualifiedName}: ${r.kind}, about ${r.rows} row(s), replica identity ${r.replicaIdentity}${r.identityIndex?.let { " ($it)" } ?: ""}")
        echo("columns:")
        for (c in r.columns) echo("  ${c.name} ${c.type}${if (c.notNull) " not null" else ""}${c.default?.let { " default $it" } ?: ""}")
        if (r.indexes.isNotEmpty()) {
            echo("indexes:")
            for (i in r.indexes) echo("  ${i.definition}${if (i.primary) "  [primary key]" else ""}")
        }
        if (r.partitions.isNotEmpty()) echo("partitions: ${r.partitions.size} (${r.partitions.first()} .. ${r.partitions.last()})")
        r.viewDefinition?.let { echo("definition:\n$it") }
    }
}

class AdminFunctionsCommand : CliktCommand(name = "admin-functions") {
    override fun help(context: Context) = "The DBA-approved functions (schema cdc_admin) the data team may call."
    override fun run() = SourceInspector(Globals.context().source).adminFunctions().forEach { echo(it) }
}

class PeekCommand : CliktCommand(name = "peek") {
    private val slot by option("--slot").required()
    private val upto by option("--upto", help = "stop at this LSN")
    private val limit by option("--limit", help = "at most N changes").int()
    private val publication by option("--publication", help = "default: the bridge's publication")
    override fun help(context: Context) =
        "Decode a pgoutput slot's pending changes without moving it (pg_logical_slot_peek_binary_changes)."

    override fun run() {
        val context = Globals.context()
        val messages = SlotPeek(context.source).peek(slot, publication ?: context.config.publication, upto?.let { Lsn.parse(it) }, limit)
        val relations = RelationCache()
        for (m in messages) {
            val line = when (val msg = PgOutputDecoder.decode(m.data)) {
                is BeginMessage -> "BEGIN xid ${msg.xid}"
                is CommitMessage -> "COMMIT end ${msg.endLsn}"
                is RelationMessage -> { relations.put(msg); "RELATION ${msg.qualifiedName} (${msg.columns.joinToString(", ") { it.name }}) identity ${msg.replicaIdentity}" }
                is InsertMessage -> relations[msg.relationId].let { "INSERT ${it.qualifiedName} ${TupleDecoder.decode(it, msg.newTuple)}" }
                is UpdateMessage -> relations[msg.relationId].let { r ->
                    "UPDATE ${r.qualifiedName} ${TupleDecoder.decode(r, msg.newTuple)}" + (msg.oldTuple?.let { " old ${TupleDecoder.decode(r, it)}" } ?: "")
                }
                is DeleteMessage -> relations[msg.relationId].let { "DELETE ${it.qualifiedName} ${TupleDecoder.decode(it, msg.oldTuple)}" }
                is TruncateMessage -> "TRUNCATE ${msg.relationIds.joinToString(", ") { relations[it].qualifiedName }}"
                else -> msg.toString()
            }
            echo("${m.lsn}\t$line")
        }
        echo("(${messages.size} message(s); the slot did not move)")
    }
}
