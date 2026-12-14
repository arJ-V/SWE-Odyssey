package com.fernbrook.cdc.cli

import com.fernbrook.cdc.app.BridgeContext
import com.fernbrook.cdc.app.ShutdownReports
import com.fernbrook.cdc.observe.CurrentLag
import com.fernbrook.cdc.observe.ExpositionParser
import com.fernbrook.cdc.observe.ExpositionWriter
import com.fernbrook.cdc.observe.LagHistory
import com.fernbrook.cdc.observe.LagHistoryText
import com.fernbrook.cdc.observe.LiveSourceProbe
import com.fernbrook.cdc.observe.MetricFamily
import com.fernbrook.cdc.observe.MetricsCollector
import com.fernbrook.cdc.observe.MetricsEndpoint
import com.fernbrook.cdc.observe.Period
import com.fernbrook.cdc.observe.Status
import com.fernbrook.cdc.observe.StatusReport
import com.fernbrook.cdc.source.TextTable
import com.fernbrook.cdc.warehouse.FileReader
import com.fernbrook.cdc.warehouse.WarehouseReaders
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.parameters.options.default
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.option
import com.github.ajalt.clikt.parameters.types.choice
import com.github.ajalt.clikt.parameters.types.int
import com.github.ajalt.clikt.parameters.types.long
import java.nio.file.Files

/**
 * `cdcctl status`: the text status as it always was, plus `--json` ([StatusReport]), which adds the
 * bridge's last stop (`.cdc/last-stop`) when there is one. Registered in place of the plain
 * status command by [Commands.register].
 */
class StatusReportCommand : CliktCommand(name = "status") {
    private val json by option("--json", help = "the same facts as one JSON document, with the bridge's last stop").flag()

    override fun help(context: Context) = "The slot, the warehouse's position, table counts, skipped relations and schema drift."

    override fun run() {
        val context = Globals.context()
        val lastStop = ShutdownReports.read(context.locations)?.let { mapOf("last_stop" to it.toMap()) } ?: emptyMap()
        if (bridgeRunning(context)) {
            val pid = Files.readString(context.locations.pidFile).trim()
            if (json) echo(StatusReport.running(pid, lastStop).trimEnd())
            else echo("bridge: running (pid $pid); stop it for the full status")
            return
        }
        context.openWarehouse(readOnly = true).use { wh ->
            if (json) {
                echo(StatusReport.collect(context.source, wh, context.policy, context.config.slot).json(lastStop).trimEnd())
            } else {
                echo(Status(context.source, wh, context.policy, context.config.slot).render(false).trimEnd())
            }
        }
    }
}

/**
 * `cdcctl lag`: bytes behind per slot now (as it always printed), or with `--history` what the
 * bridge applied over time ([LagHistory]). Registered in place of the plain lag command by
 * [Commands.register].
 */
class LagReportCommand : CliktCommand(name = "lag") {
    private val history by option("--history", help = "what the bridge applied over time, from meta.applied_batches").flag()
    private val groupBy by option("--by", help = "with --history: group by day or hour (UTC)").choice("day", "hour").default("day")
    private val last by option("--last", help = "with --history: how many days or hours, up to the newest batch (default 14 days, 48 hours)").int()
    private val batches by option("--batches", help = "with --history: list the batches themselves, from --since or --from-batch").flag()
    private val since by option("--since", help = "with --batches: the first batch written at or after this time (UTC: 2025-03-04, 2025-03-04T10:15)")
    private val until by option("--until", help = "with --batches: stop before this time")
    private val fromBatch by option("--from-batch", help = "with --batches: start at this batch id").long()
    private val limit by option("--limit", help = "with --batches: at most this many rows").int().default(50)
    private val slot by option("--slot", help = "with --history: another slot's batches (default: the bridge's slot)")
    private val json by option("--json", help = "JSON instead of text").flag()
    private val pretty by option("--pretty", help = "without --history: sizes as pg_size_pretty prints them").flag()

    override fun help(context: Context) =
        "How far each slot is behind the source's current WAL position; with --history, what the bridge applied over time."

    override fun run() {
        val context = Globals.context()
        if (!history) {
            if (batches || since != null || until != null || fromBatch != null || slot != null || last != null) {
                throw CommandFailed("--batches, --since, --until, --from-batch, --slot and --last go with --history")
            }
            val view = LiveSourceProbe(context.source).read()
            echo((if (json) CurrentLag.json(view, context.config.slot) else CurrentLag.text(view, pretty)).trimEnd())
            return
        }
        val slotName = slot ?: context.config.slot
        WarehouseReaders.open(context.warehousePath, context.locations.adminSocket, 60_000).use { reader ->
            val h = LagHistory(reader, slotName)
            if (batches) {
                if ((since == null) == (fromBatch == null)) {
                    throw CommandFailed("--batches needs --since TIME or --from-batch N (the summary, `cdcctl lag --history`, shows when batches were written)")
                }
                val start = try {
                    LagHistory.Start(since?.let(LagHistory::parseTime), fromBatch)
                } catch (e: IllegalArgumentException) {
                    throw CommandFailed(e.message ?: "bad start")
                }
                val end = until?.let { runCatching { LagHistory.parseTime(it) }.getOrElse { e -> throw CommandFailed(e.message ?: "bad --until") } }
                val page = h.batches(start, end, limit)
                echo((if (json) LagHistoryText.batchesJson(slotName, page) else LagHistoryText.batches(slotName, page)).trimEnd())
            } else {
                if (since != null || until != null || fromBatch != null) throw CommandFailed("--since, --until and --from-batch go with --batches")
                val period = Period.of(groupBy)
                val rows = h.summary(period, last ?: if (period == Period.DAY) 14 else 48)
                echo((if (json) LagHistoryText.summaryJson(slotName, period, rows) else LagHistoryText.summary(slotName, period, rows)).trimEnd())
            }
            if (!json) echo("(${reader.via})")
        }
    }
}

/**
 * `cdcctl metrics`: the bridge's metrics page. With the bridge running, it is fetched from the
 * bridge's endpoint (the address in `.cdc/metrics.addr`); with the bridge stopped, it is collected
 * here from the warehouse (read-only) and the source, and then also carries the schema drift that
 * `status` shows. `--from URL` reads any endpoint.
 */
class MetricsCommand : CliktCommand(name = "metrics") {
    private val from by option("--from", help = "read this endpoint (http://host:port/metrics) instead")
    private val only by option("--only", help = "families whose name starts with this (cdc_slot_, cdc_table_)")
    private val table by option("--table", help = "one line per sample, aligned, instead of the text format").flag()

    override fun help(context: Context) = "The bridge's metrics (Prometheus text format): slots, checkpoints, batches, tables."

    override fun run() {
        val context = Globals.context()
        val text = from?.let { MetricsEndpoint.fetch(it) } ?: localPage(context)
        val families = if (only == null && !table) null else ExpositionParser.parse(text).filter { f -> only?.let { f.name.startsWith(it) } ?: true }
        when {
            families == null -> echo(text.trimEnd())
            table -> echo(tableText(families).trimEnd())
            else -> echo(ExpositionWriter.write(families).trimEnd())
        }
    }

    private fun localPage(context: BridgeContext): String {
        if (bridgeRunning(context)) {
            val address = MetricsEndpoint.discover(context.locations.stateDir)
            if (address != null) return MetricsEndpoint.fetch(address.url())
            // A bridge started without its endpoint: read through its admin socket instead (no drift).
            return WarehouseReaders.open(context.warehousePath, context.locations.adminSocket, 60_000).use { reader ->
                collect(MetricsCollector(reader, LiveSourceProbe(context.source), context.policy, context.config.slot, context.config.publication, { true }))
            }
        }
        return context.openWarehouse(readOnly = true).use { wh ->
            val collector = MetricsCollector(
                FileReader(wh, 60_000), LiveSourceProbe(context.source), context.policy, context.config.slot, context.config.publication,
                bridgeUp = { false },
                drift = { Status(context.source, wh, context.policy, context.config.slot).drift() },
            )
            collect(collector)
        }
    }

    private fun collect(collector: MetricsCollector): String {
        val page = ExpositionWriter.write(collector.collect())
        for (e in collector.lastErrors) echo("metrics: could not read ${e.what}: ${e.message}", err = true)
        return page
    }

    private fun tableText(families: List<MetricFamily>): String {
        val t = TextTable(listOf("metric", "labels", "value"), indent = "")
        for (f in families.sortedBy { it.name }) {
            for (s in f.samples) {
                val labels = f.labelNames.indices.joinToString(",") { "${f.labelNames[it]}=${s.labels[it]}" }.ifEmpty { "-" }
                t.row(f.name, labels, ExpositionWriter.number(s.value))
            }
        }
        return t.render()
    }
}
