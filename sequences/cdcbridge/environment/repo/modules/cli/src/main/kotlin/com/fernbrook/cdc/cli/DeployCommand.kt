package com.fernbrook.cdc.cli

import com.fernbrook.cdc.exports.Exports
import com.fernbrook.cdc.marts.MartBuilder
import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import com.fernbrook.cdc.source.SourceOps
import com.fernbrook.cdc.warehouse.Migrations
import com.fernbrook.cdc.warehouse.Restore
import com.fernbrook.cdc.warehouse.WarehouseOps
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.multiple
import com.github.ajalt.clikt.parameters.options.option
import java.nio.file.Files

val COMPONENTS = listOf("build", "source_ops", "warehouse", "warehouse_ops", "marts", "exports", "schedules")

class DeployCommand : CliktCommand(name = "deploy") {
    private val all by option("--all", help = "every component, in order").flag()
    private val components by option("--component", help = "one of: ${COMPONENTS.joinToString(", ")}").multiple()

    override fun help(context: Context) =
        "Bring the source and the warehouse to this tree's state (runbook release.md). Idempotent; starts nothing."

    override fun run() {
        val chosen = if (all || components.isEmpty()) COMPONENTS else components
        chosen.forEach { if (it !in COMPONENTS) throw CommandFailed("unknown component '$it' (${COMPONENTS.joinToString(", ")})") }
        val context = Globals.context()
        for (component in COMPONENTS.filter { it in chosen }) {
            when (component) {
                "build" -> echo("build: up to date (bin/cdcctl builds the tree before every command)")
                "source_ops" -> {
                    val n = SourceOps(context.source, context.root).applyPending { echo(it) }
                    echo("source_ops: ${if (n == 0) "nothing to apply" else "$n step(s) applied"}")
                }
                "warehouse" -> {
                    requireBridgeStopped(context)
                    val attached = Restore.attach(
                        context.locations.production, context.warehousePath, context.source.systemIdentifier(), replace = false,
                    ) { echo(it) }
                    if (!attached) echo("warehouse: ${context.warehousePath} present")
                    context.openWarehouse().use { wh ->
                        val n = Migrations(wh, context.locations.migrations).applyPending { echo(it) }
                        echo("warehouse: ${if (n == 0) "no migrations to apply" else "$n migration(s) applied"}")
                    }
                }
                "warehouse_ops" -> {
                    requireBridgeStopped(context)
                    context.openWarehouse().use { wh ->
                        val n = WarehouseOps(wh, context.locations.ops, opRegistry(context, wh)).applyPending { echo(it) }
                        echo("warehouse_ops: ${if (n == 0) "nothing to apply" else "$n step(s) applied"}")
                    }
                }
                "marts" -> {
                    requireBridgeStopped(context)
                    context.openWarehouse().use { wh -> MartBuilder.build(wh) { echo(it) } }
                }
                "exports" -> context.openWarehouse(readOnly = true).use { wh ->
                    echo("exports: ${Exports.validate(wh)} definition(s) valid")
                }
                "schedules" -> echo("schedules: ${Schedules.load(context.root).size} job(s) in deploy/schedules.yaml")
            }
        }
    }
}

data class ScheduledJob(val name: String, val command: String, val cron: String)

object Schedules {
    fun load(root: java.nio.file.Path): List<ScheduledJob> {
        val path = root.resolve("deploy/schedules.yaml")
        if (!Files.exists(path)) return emptyList()
        val jobs = YamlView(path.toString(), YamlDocs.load(path)).map("jobs")
        return jobs.map { (name, v) ->
            @Suppress("UNCHECKED_CAST")
            val job = YamlView("deploy/schedules.yaml#$name", v as Map<String, Any?>)
            val command = job.string("command")
            if (!command.startsWith("cdcctl ")) throw CommandFailed("deploy/schedules.yaml#$name: command must be a cdcctl command")
            ScheduledJob(name, command, job.string("cron"))
        }
    }
}
