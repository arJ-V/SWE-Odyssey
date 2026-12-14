package com.fernbrook.cdc.cli

import com.fernbrook.cdc.dq.DataQuality
import com.fernbrook.cdc.dump.NightlyDump
import com.fernbrook.cdc.exports.Exports
import com.fernbrook.cdc.marts.MartBuilder
import com.fernbrook.cdc.warehouse.Migrations
import com.fernbrook.cdc.warehouse.Warehouse
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.ProgramResult
import com.github.ajalt.clikt.core.subcommands
import com.github.ajalt.clikt.parameters.arguments.argument
import com.github.ajalt.clikt.parameters.options.option
import com.github.ajalt.clikt.parameters.options.required
import java.nio.file.Files
import java.nio.file.Path
import java.time.LocalDate
import java.util.concurrent.TimeUnit

class MartsCommand : CliktCommand(name = "marts") {
    init {
        subcommands(object : CliktCommand(name = "build") {
            override fun help(context: Context) = "Create or replace every mart view."
            override fun run() {
                val context = Globals.context()
                requireBridgeStopped(context)
                context.openWarehouse().use { MartBuilder.build(it) { line -> echo(line) } }
            }
        }, MartsDepsCommand(), MartsConsumersCommand())
    }
    override fun help(context: Context) = "The SQL marts."
    override fun run() = Unit
}

class ExportCommand : CliktCommand(name = "export") {
    private val name by argument(help = "export name (resources/exports/index.txt)")
    private val date by option("--date", help = "business date, YYYY-MM-DD").required()
    private val out by option("--out", help = "default .cdc/exports/NAME/DATE.csv")
    override fun help(context: Context) = "Write an export as CSV."
    override fun run() {
        val context = Globals.context()
        val target = out?.let { Path.of(it) } ?: context.locations.exportsDir.resolve(name).resolve("$date.csv")
        val rows = context.openWarehouse(readOnly = true).use { Exports.write(it, name, LocalDate.parse(date), target) }
        echo("$name: $rows row(s) written to $target")
    }
}

class DqCommand : CliktCommand(name = "dq") {
    init {
        subcommands(DqRunCommand(), DqSampleCommand())
    }
    override fun help(context: Context) = "Data-quality rules."
    override fun run() = Unit
}

class DumpCommand : CliktCommand(name = "dump") {
    init {
        subcommands(object : CliktCommand(name = "run") {
            private val date by option("--date", help = "business date (default: today)")
            override fun help(context: Context) = "Run the nightly dump now (it runs at 02:00 from deploy/schedules.yaml)."
            override fun run() {
                val context = Globals.context()
                requireBridgeStopped(context)
                val day = date?.let { LocalDate.parse(it) } ?: LocalDate.now()
                val r = context.openWarehouse().use { NightlyDump(context.source, it).run(day) }
                echo("dump ${r.day}: ${r.catalogueRows} catalogue row(s), ${r.productRows} product(s)")
            }
        }, object : CliktCommand(name = "status") {
            override fun help(context: Context) = "The last runs of the nightly dump."
            override fun run() {
                val context = Globals.context()
                context.openWarehouse(readOnly = true).use { wh ->
                    for (r in NightlyDump(context.source, wh).status()) echo(r.values.joinToString("\t"))
                }
            }
        })
    }
    override fun help(context: Context) = "The legacy nightly dump of the catalogue (ADR 0012)."
    override fun run() = Unit
}

class VerifyCommand : CliktCommand(name = "verify") {
    override fun help(context: Context) =
        "The house gate (cdc-gate, rules in the ADRs), then the marts, exports and dq rules built against an empty warehouse."

    override fun run() {
        val context = Globals.context()
        val jar = System.getenv("CDC_GATE_JAR") ?: "/opt/cdc-tools/cdc-gate.jar"
        val java = ProcessHandle.current().info().command().orElse("java")
        val gate = ProcessBuilder(java, "-jar", jar, "check", "--repo", context.root.toString()).redirectErrorStream(true).start()
        val output = gate.inputStream.bufferedReader().readText()
        gate.waitFor(120, TimeUnit.SECONDS)
        echo(output.trimEnd())
        var failed = gate.exitValue() != 0
        try {
            Warehouse.inMemory().use { wh ->
                wh.executeScript(Files.readString(context.locations.baseline))
                Migrations(wh, context.locations.migrations).applyPending { }
                MartBuilder.build(wh)
                Exports.validate(wh)
                val broken = DataQuality.run(wh).filter { it.error != null }
                for (b in broken) echo("FAIL dq  ${b.rule.name}: ${b.error}")
                if (broken.isNotEmpty()) failed = true
            }
            echo("empty-schema build: ok")
        } catch (e: Exception) {
            echo("FAIL empty-schema build: ${e.message}")
            failed = true
        }
        if (failed) throw ProgramResult(1)
        echo("verify: ok")
    }
}
