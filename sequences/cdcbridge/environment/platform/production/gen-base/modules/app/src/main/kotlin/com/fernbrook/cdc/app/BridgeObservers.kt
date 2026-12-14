package com.fernbrook.cdc.app

import com.fernbrook.cdc.apply.RunResult
import com.fernbrook.cdc.observe.ExpositionWriter
import com.fernbrook.cdc.observe.LiveSourceProbe
import com.fernbrook.cdc.observe.MetricsAddress
import com.fernbrook.cdc.observe.MetricsCollector
import com.fernbrook.cdc.observe.MetricsServer
import com.fernbrook.cdc.source.BridgeEnv
import com.fernbrook.cdc.warehouse.AdminAnswer
import com.fernbrook.cdc.warehouse.AdminHandler
import com.fernbrook.cdc.warehouse.AdminRequest
import com.fernbrook.cdc.warehouse.ResultTable
import com.fernbrook.cdc.warehouse.Warehouse
import com.fernbrook.cdc.warehouse.WarehouseReader
import org.slf4j.LoggerFactory
import java.time.Instant

/**
 * What the bridge process runs beside the stream to be watched: the metrics endpoint while it
 * streams, and the shutdown report when it stops. Opened once the warehouse is open and closed
 * before it is:
 *
 * ```
 * BridgeObservers.start(context, warehouse).use { observers ->
 *     val result = context.runner(warehouse).runContinuously { stop.get() }
 *     observers.stopped(result)
 * }
 * ```
 *
 * The endpoint reads the warehouse through an [AdminHandler] of its own: a duplicate of the
 * bridge's connection, which sees committed batches only and whose reads never run on the
 * applier's connection. Neither part writes the warehouse or the source.
 */
class BridgeObservers private constructor(
    private val context: BridgeContext,
    private val warehouse: Warehouse,
    private val metrics: MetricsServer?,
    private val handler: AdminHandler?,
    val startedAt: Instant,
    private val pid: Long,
) : AutoCloseable {
    private val log = LoggerFactory.getLogger(BridgeObservers::class.java)

    /** Where metrics are served, or null when `CDC_METRICS_ADDR=off` (or the endpoint could not bind). */
    val metricsAddress: MetricsAddress? get() = metrics?.bound

    /** A clean stop: [result] is what the stream returned. Writes `.cdc/last-stop` and returns the report. */
    fun stopped(result: RunResult): ShutdownReport = report(result, null)

    /** A stop by [error]. Writes `.cdc/last-stop` and returns the report. */
    fun failed(error: Throwable): ShutdownReport = report(null, error)

    private fun report(result: RunResult?, error: Throwable?): ShutdownReport {
        val r = ShutdownReports.of(pid, context.config.slot, startedAt, Instant.now(), warehouse, result, error)
        runCatching { ShutdownReports.write(context.locations, r) }.onFailure { log.warn("could not write {}: {}", ShutdownReports.file(context.locations), it.message) }
        println(r.line())
        return r
    }

    override fun close() {
        runCatching { metrics?.close() }
        runCatching { handler?.close() }
    }

    companion object {
        /**
         * Starts the endpoint (unless turned off) and notes the start time. A port that cannot be
         * bound is logged and the bridge streams without metrics: observability never stops capture.
         */
        fun start(context: BridgeContext, warehouse: Warehouse, setting: String? = metricsSetting(context)): BridgeObservers {
            val log = LoggerFactory.getLogger(BridgeObservers::class.java)
            val started = Instant.now()
            val pid = ProcessHandle.current().pid()
            val address = MetricsAddress.fromSetting(setting)
            if (address == null) return BridgeObservers(context, warehouse, null, null, started, pid)
            val handler = AdminHandler(warehouse)
            val collector = MetricsCollector(
                warehouse = HandlerReader(handler),
                source = LiveSourceProbe(context.source, "cdcbridge-metrics"),
                policy = context.policy,
                slot = context.config.slot,
                publication = context.config.publication,
                bridgeUp = { true },
            )
            val server = MetricsServer(address, { ExpositionWriter.write(collector.collect()) })
            return try {
                val bound = server.start(context.locations.stateDir.resolve(MetricsServer.ADDRESS_FILE))
                println("cdcbridge: metrics at ${bound.url()}")
                BridgeObservers(context, warehouse, server, handler, started, pid)
            } catch (e: java.io.IOException) {
                log.warn("metrics endpoint not started on {}: {}", address, e.message)
                println("cdcbridge: metrics endpoint not started on $address (${e.message}); streaming without it")
                handler.close()
                BridgeObservers(context, warehouse, null, null, started, pid)
            }
        }

        /** `CDC_METRICS_ADDR` from the environment, else from `deploy/bridge.env`, else the default. */
        fun metricsSetting(context: BridgeContext): String? =
            context.env[MetricsAddress.SETTING] ?: runCatching { BridgeEnv.read(context.root.resolve("deploy/bridge.env"))[MetricsAddress.SETTING] }.getOrNull()
    }
}

/**
 * A [WarehouseReader] over the bridge's own admin handler, in-process: the same requests the
 * socket would carry (version 2, with deadlines), without the socket.
 */
class HandlerReader(private val handler: (String) -> String, private val timeoutMs: Long = 30_000) : WarehouseReader {
    override val via: String = "in the bridge"

    override fun read(sql: String, maxRows: Int?): ResultTable =
        AdminAnswer.parse(handler(AdminRequest(sql, timeoutMs, maxRows).encode())).table
}
