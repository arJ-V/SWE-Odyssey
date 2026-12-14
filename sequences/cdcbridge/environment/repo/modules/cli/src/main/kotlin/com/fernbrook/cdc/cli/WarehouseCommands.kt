package com.fernbrook.cdc.cli

import com.fernbrook.cdc.policy.Decision
import com.fernbrook.cdc.source.SourceOps
import com.fernbrook.cdc.warehouse.AdminSocketClient
import com.fernbrook.cdc.warehouse.Migrations
import com.fernbrook.cdc.warehouse.Restore
import com.fernbrook.cdc.warehouse.Tsv
import com.fernbrook.cdc.warehouse.Warehouse
import com.fernbrook.cdc.warehouse.WarehouseOps
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.subcommands
import com.github.ajalt.clikt.parameters.arguments.argument
import com.github.ajalt.clikt.parameters.types.int
import java.nio.file.Files
import java.nio.file.Path

class WhCommand(name: String) : CliktCommand(name = name) {
    init {
        subcommands(
            WhQueryCommand(), WhRestoreCommand(), WhHistoryCommand(), WhInitCommand(),
            WhTablesCommand(), WhColumnsCommand(), WhSizeCommand(), WhExplainCommand(),
        )
    }
    override fun help(context: Context) = "Warehouse access."
    override fun run() = Unit
}

class WhQueryCommand : CliktCommand(name = "query") {
    private val sql by argument()
    override fun help(context: Context) = "Run a read-only SQL query on the warehouse (through the bridge while it runs)."
    override fun run() {
        val context = Globals.context()
        if (bridgeRunning(context) && AdminSocketClient.available(context.locations.adminSocket)) {
            echo(AdminSocketClient.query(context.locations.adminSocket, sql).trimEnd())
        } else {
            context.openWarehouse(readOnly = true).use { echo(Tsv.of(it, sql).trimEnd()) }
        }
    }
}

class WhRestoreCommand : CliktCommand(name = "restore") {
    override fun help(context: Context) =
        "Replace this working tree's warehouse with a fresh copy of production's (after the source was restored; runbook on-call.md)."

    override fun run() {
        val context = Globals.context()
        if (context.rehearsal != null) throw CommandFailed("rehearsal warehouses are made by `cdcctl rehearse new`")
        requireBridgeStopped(context)
        Restore.attach(context.locations.production, context.warehousePath, context.source.systemIdentifier(), replace = true) { echo(it) }
        echo("warehouse restored; run `cdcctl deploy --all` to bring it to this tree's state")
    }
}

class WhHistoryCommand : CliktCommand(name = "history") {
    private val table by argument()
    private val key by argument(help = "key value; for a composite key, values joined by '|'")
    override fun help(context: Context) = "Every change the warehouse holds for one row (hist.<table>_changes), oldest first."
    override fun run() {
        val context = Globals.context()
        val t = context.policy.table(table)
        val values = key.split('|')
        if (values.size != t.key.size) throw CommandFailed("$table is keyed by ${t.key.joinToString(", ")}")
        val where = t.key.zip(values).joinToString(" AND ") { (c, v) -> "CAST(\"$c\" AS VARCHAR) = '${v.replace("'", "''")}'" }
        val sql = "SELECT * FROM hist.${table}_changes WHERE $where ORDER BY _cdc_lsn, _cdc_seq"
        if (bridgeRunning(context)) echo(AdminSocketClient.query(context.locations.adminSocket, sql).trimEnd())
        else context.openWarehouse(readOnly = true).use { echo(Tsv.of(it, sql).trimEnd()) }
    }
}

class WhInitCommand : CliktCommand(name = "init") {
    private val path by argument(help = "where to create the warehouse file")
    override fun help(context: Context) =
        "Create an empty warehouse from the baseline schema and this tree's migrations (scratch and DR warehouses)."

    override fun run() {
        val context = Globals.context()
        val target = Path.of(path)
        if (Files.exists(target)) throw CommandFailed("$target exists")
        Warehouse.open(target).use { wh ->
            wh.executeScript(Files.readString(context.locations.baseline))
            Migrations(wh, context.locations.migrations).applyPending { echo(it) }
        }
        echo("created $target")
    }
}

class OpsCommand : CliktCommand(name = "ops") {
    init {
        subcommands(OpsListCommand(), OpsShowCommand(), OpsDiffCommand())
    }
    override fun help(context: Context) = "The source ops, warehouse migration and warehouse ops ledgers (ADR 0007, 0008)."
    override fun run() = Unit
}

class OpsListCommand : CliktCommand(name = "list") {
    override fun help(context: Context) = "Applied and pending steps of each ledger."
    override fun run() {
        val context = Globals.context()
        echo("source ops (cdc_state.ops_applied at the source):")
        val sourceApplied = SourceOps(context.source, context.root).applied()
        for (a in sourceApplied) echo("  %04d %-40s %-22s applied %s".format(a.number, a.name, a.kind, a.appliedAt))
        for (s in SourceOps.steps(context.root).filter { st -> sourceApplied.none { it.number == st.number } }) {
            echo("  %04d %-40s %-22s pending".format(s.number, s.name, s.kind))
        }
        context.openWarehouse(readOnly = true).use { wh ->
            echo("warehouse migrations (meta.schema_migrations):")
            val mig = Migrations(wh, context.locations.migrations).applied()
            for ((n, name) in mig) echo("  %04d %-40s applied".format(n, name))
            for (f in Migrations.files(context.locations.migrations).filter { it.number !in mig }) echo("  %04d %-40s pending".format(f.number, f.name))
            echo("warehouse ops (meta.ops_applied):")
            val ops = WarehouseOps(wh, context.locations.ops, opRegistry(context, wh))
            val applied = ops.applied()
            wh.query("SELECT number, name, kind, applied_at::VARCHAR FROM meta.ops_applied ORDER BY number") {
                echo("  %04d %-40s %-22s applied %s".format(it.getInt(1), it.getString(2), it.getString(3), it.getString(4)))
            }
            for (s in WarehouseOps.steps(context.locations.ops).filter { it.number !in applied }) {
                echo("  %04d %-40s %-22s pending".format(s.number, s.name, s.kind))
            }
            echo("op kinds: " + opRegistry(context, wh).kinds().entries.joinToString("; ") { "${it.key}: ${it.value}" })
        }
    }
}

class OpsShowCommand : CliktCommand(name = "show") {
    private val number by argument().int()
    override fun help(context: Context) = "Print a step from the tree."
    override fun run() {
        val context = Globals.context()
        val tag = "%04d_".format(number)
        val files = listOf(context.root.resolve("source/ops"), context.locations.ops, context.locations.migrations)
            .filter { Files.isDirectory(it) }
            .flatMap { d -> Files.list(d).use { s -> s.toList() } }
            .filter { it.fileName.toString().startsWith(tag) }
        if (files.isEmpty()) throw CommandFailed("no step $tag in the tree (applied steps are pruned; see `cdcctl ops list`)")
        for (f in files) {
            echo("== ${context.root.relativize(f)}")
            echo(Files.readString(f).trimEnd())
        }
    }
}

/** Used by tests and docs: how a column of a table is treated. */
fun describeDecision(d: Decision): String = when (d) {
    Decision.Allow -> "allow"
    is Decision.Hash -> "hash (${d.kind})"
    Decision.Redact -> "redact"
    Decision.Exclude -> "exclude"
}
