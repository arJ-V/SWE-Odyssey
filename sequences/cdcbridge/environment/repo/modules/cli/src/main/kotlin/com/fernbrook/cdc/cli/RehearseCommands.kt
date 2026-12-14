package com.fernbrook.cdc.cli

import com.fernbrook.cdc.app.BridgeContext
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.execute
import com.fernbrook.cdc.source.rows
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.subcommands
import com.github.ajalt.clikt.parameters.arguments.argument
import java.nio.file.Files
import java.nio.file.StandardCopyOption

private const val MAX_LIVE = 3
private val NAME = Regex("[a-z][a-z0-9_]{0,20}")

class RehearseCommand : CliktCommand(name = "rehearse") {
    init {
        subcommands(RehearseNewCommand(), RehearseSqlCommand(), RehearseDropCommand(), RehearseGcCommand(), RehearseListCommand())
    }
    override fun help(context: Context) =
        "Rehearsals (runbook rehearsal.md): a clone of the shop as of the snapshot, with its own slot and warehouse copy."
    override fun run() = Unit
}

private fun liveClones(source: Source): List<String> = source.use { c ->
    c.rows("SELECT datname FROM pg_database WHERE datname LIKE 'shop\\_rh\\_%' ORDER BY 1").map { it["datname"]!! }
}

private fun mainContext(): BridgeContext = BridgeContext(BridgeContext.findRoot(Globals.root), null)

class RehearseNewCommand : CliktCommand(name = "new") {
    private val name by argument()
    override fun help(context: Context) =
        "Clone shop_template into shop_rh_NAME, create slot rh_NAME there, and copy the warehouse to .cdc/rehearse/NAME/."

    override fun run() {
        if (!NAME.matches(name)) throw CommandFailed("rehearsal names are lower-case letters, digits and _ (at most 21)")
        val context = mainContext()
        requireBridgeStopped(context)
        val clones = liveClones(context.source)
        if ("shop_rh_$name" in clones) throw CommandFailed("rehearsal $name exists (`cdcctl rehearse drop $name` first)")
        if (clones.size >= MAX_LIVE) {
            throw CommandFailed("$MAX_LIVE rehearsals are live (${clones.joinToString(", ")}): drop one first; each one's slot holds WAL")
        }
        context.source.use { it.execute("CREATE DATABASE shop_rh_$name TEMPLATE shop_template STRATEGY FILE_COPY") }
        Source(context.config.forDatabase("shop_rh_$name")).use { c ->
            c.rows("SELECT lsn::text FROM pg_create_logical_replication_slot(?, 'pgoutput')", "rh_$name")
        }
        val target = context.locations.rehearsalWarehouse(name)
        Files.createDirectories(target.parent)
        Files.copy(context.warehousePath, target, StandardCopyOption.REPLACE_EXISTING)
        echo("rehearsal $name: database shop_rh_$name, slot rh_$name, warehouse $target")
        echo("use it with `cdcctl --rehearsal $name <command>`; write as the storefront with `cdcctl rehearse sql $name '<sql>'`")
    }
}

class RehearseSqlCommand : CliktCommand(name = "sql") {
    private val name by argument()
    private val sql by argument()
    override fun help(context: Context) = "Run SQL in the clone as shop_sandbox (the storefront's rights, in rehearsals only)."
    override fun run() {
        val context = mainContext()
        val password = context.env["SHOP_SANDBOX_PASSWORD"] ?: throw CommandFailed("SHOP_SANDBOX_PASSWORD is not set (see /shared/agent/credentials.env)")
        val sandbox = Source(context.config.forDatabase("shop_rh_$name").withUser("shop_sandbox", password))
        sandbox.use { c ->
            c.createStatement().use { st ->
                if (st.execute(sql)) {
                    st.resultSet.use { rs ->
                        val md = rs.metaData
                        echo((1..md.columnCount).joinToString("\t") { md.getColumnLabel(it) })
                        while (rs.next()) echo((1..md.columnCount).joinToString("\t") { rs.getString(it) ?: "NULL" })
                    }
                } else {
                    echo("${st.updateCount} row(s)")
                }
            }
        }
    }
}

class RehearseDropCommand : CliktCommand(name = "drop") {
    private val name by argument()
    override fun help(context: Context) = "Drop the clone (and with it its slot), then the warehouse copy."
    override fun run() {
        val context = mainContext()
        context.source.use { it.execute("DROP DATABASE IF EXISTS shop_rh_$name") }
        context.locations.rehearsalDir(name).toFile().deleteRecursively()
        echo("rehearsal $name dropped")
    }
}

class RehearseGcCommand : CliktCommand(name = "gc") {
    override fun help(context: Context) = "Drop every clone (shop_rh_*) whose warehouse copy is gone."
    override fun run() {
        val context = mainContext()
        for (db in liveClones(context.source)) {
            val name = db.removePrefix("shop_rh_")
            if (!Files.exists(context.locations.rehearsalWarehouse(name))) {
                context.source.use { it.execute("DROP DATABASE IF EXISTS $db") }
                echo("dropped $db (no warehouse copy)")
            }
        }
    }
}

class RehearseListCommand : CliktCommand(name = "list") {
    override fun help(context: Context) = "Live rehearsals."
    override fun run() {
        val context = mainContext()
        for (db in liveClones(context.source)) {
            val name = db.removePrefix("shop_rh_")
            echo("$name\t$db\tslot rh_$name\t${if (Files.exists(context.locations.rehearsalWarehouse(name))) "warehouse copy present" else "no warehouse copy"}")
        }
    }
}
