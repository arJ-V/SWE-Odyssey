package com.fernbrook.cdc.cli

import com.fernbrook.cdc.app.Bridge
import com.fernbrook.cdc.apply.FaultPoint
import com.fernbrook.cdc.bootstrap.ProgressLines
import com.fernbrook.cdc.bootstrap.Resync
import com.fernbrook.cdc.observe.Status
import com.fernbrook.cdc.parity.Parity
import com.fernbrook.cdc.parity.ParityReport
import com.fernbrook.cdc.source.SourceInspector
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.ProgramResult
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.option
import com.github.ajalt.clikt.parameters.options.required
import com.github.ajalt.clikt.parameters.types.int
import java.nio.file.Files
import java.util.concurrent.TimeUnit

class RunCommand : CliktCommand(name = "run") {
    private val foreground by option("--foreground", help = "stay attached; stop with Ctrl-C").flag()
    override fun help(context: Context) = "Start the bridge (one process per working tree), streaming until `cdcctl stop`."

    override fun run() {
        val context = Globals.context()
        if (bridgeRunning(context)) throw CommandFailed("the bridge is already running (pid ${Files.readString(context.locations.pidFile).trim()})")
        if (foreground) throw ProgramResult(Bridge.run(context))
        Files.createDirectories(context.locations.stateDir)
        val args = mutableListOf("--root", context.root.toString())
        context.rehearsal?.let { args += listOf("--rehearsal", it) }
        val pb = ProcessBuilder(javaCommand("com.fernbrook.cdc.app.BridgeMainKt", *args.toTypedArray()))
            .redirectErrorStream(true)
            .redirectOutput(ProcessBuilder.Redirect.appendTo(context.locations.bridgeLog.toFile()))
        val process = pb.start()
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20)
        while (System.nanoTime() < deadline) {
            if (!process.isAlive) throw CommandFailed("the bridge exited at once (exit ${process.exitValue()}): see ${context.locations.bridgeLog}")
            if (Files.exists(context.locations.adminSocket) && Files.exists(context.locations.pidFile)) {
                echo("bridge started (pid ${process.pid()}), log ${context.locations.bridgeLog}")
                return
            }
            Thread.sleep(100)
        }
        echo("bridge starting (pid ${process.pid()}), log ${context.locations.bridgeLog}")
    }
}

class StopCommand : CliktCommand(name = "stop") {
    override fun help(context: Context) = "Stop the bridge after its current batch."
    override fun run() {
        val context = Globals.context()
        if (!bridgeRunning(context)) { echo("bridge is not running"); return }
        val pid = Files.readString(context.locations.pidFile).trim().toLong()
        val handle = ProcessHandle.of(pid).orElseThrow()
        handle.destroy()
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30)
        while (handle.isAlive && System.nanoTime() < deadline) Thread.sleep(100)
        if (handle.isAlive) throw CommandFailed("the bridge (pid $pid) did not stop within 30 s")
        echo("bridge stopped")
    }
}

class StatusCommand : CliktCommand(name = "status") {
    override fun help(context: Context) = "The slot, the warehouse's position, table counts, skipped relations and schema drift."
    override fun run() {
        val context = Globals.context()
        val running = bridgeRunning(context)
        if (running) {
            echo("bridge: running (pid ${Files.readString(context.locations.pidFile).trim()}); stop it for the full status")
            return
        }
        context.openWarehouse(readOnly = true).use { wh ->
            echo(Status(context.source, wh, context.policy, context.config.slot).render(running).trimEnd())
        }
    }
}

class LagCommand : CliktCommand(name = "lag") {
    override fun help(context: Context) = "How far each slot is behind the source's current WAL position."
    override fun run() {
        val context = Globals.context()
        val current = context.source.currentWalLsn()
        echo("source at $current")
        for (s in SourceInspector(context.source).slots()) {
            val behind = s.confirmedFlush?.let { current.value - it.value }
            echo("${s.name}: ${behind?.let { "$it byte(s) behind" } ?: "no confirmed position"}${if (s.active) " (active)" else ""}")
        }
    }
}

class SyncOnceCommand : CliktCommand(name = "sync-once") {
    private val maxTxns by option("--max-txns", help = "stop after N transactions").int()
    override fun help(context: Context) =
        "Stream until caught up with the source's current position (or N transactions), commit, confirm, exit."

    override fun run() {
        val context = Globals.context()
        requireBridgeStopped(context)
        context.openWarehouse().use { wh ->
            val r = context.runner(wh) { echo(it) }.syncOnce(maxTxns)
            echo("sync-once: ${r.transactions} transaction(s), ${r.changes} change(s) in ${r.batches} batch(es); at ${r.position}")
        }
    }
}

class SimulateFailoverCommand : CliktCommand(name = "simulate-failover") {
    private val at by option("--at", help = "fault point[:n]: after-receive, after-apply, after-commit, after-confirm").required()
    override fun help(context: Context) =
        "The quarterly failover drill (runbook failover-drill.md): run the bridge until a fault point kills it, then restart it."

    override fun run() {
        FaultPoint.parse(at.substringBefore(':'))
        val context = Globals.context()
        requireBridgeStopped(context)
        val args = mutableListOf("--root", context.root.toString())
        context.rehearsal?.let { args += listOf("--rehearsal", it) }
        args += "sync-once"
        val pb = ProcessBuilder(javaCommand("com.fernbrook.cdc.cli.MainKt", *args.toTypedArray())).inheritIO()
        pb.environment()["CDC_FAULT_POINT"] = at
        val code = pb.start().waitFor()
        echo("simulate-failover: the bridge exited with $code at $at; restarting")
        context.openWarehouse().use { wh ->
            val r = context.runner(wh) { echo(it) }.syncOnce()
            echo("simulate-failover: after restart ${r.transactions} transaction(s) in ${r.batches} batch(es); at ${r.position}")
        }
    }
}

class BootstrapCommand : CliktCommand(name = "bootstrap") {
    private val table by option("--table").required()
    override fun help(context: Context) = "Initial load of a table (runbook bootstrap-a-table.md). In a release, use a `bootstrap` ops step."
    override fun run() {
        val context = Globals.context()
        requireBridgeStopped(context)
        context.openWarehouse().use { wh ->
            val n = Resync(context.source, wh, context.policy, context.masker(wh), context.config.slot).bootstrap(table)
            echo("bootstrap $table: $n row(s)")
        }
    }
}

class ResyncCommand : CliktCommand(name = "resync") {
    private val table by option("--table").required()
    private val where by option("--where", help = "SQL condition on the source table")
    private val chunkRows by option("--chunk-rows", metavar = "N", help = "read in key ranges of N rows inside one snapshot, with a progress line (ADR 0023)").int()
    override fun help(context: Context) = "Re-read rows from the source through the applier. In a release, use a `resync` ops step."
    override fun run() {
        val context = Globals.context()
        requireBridgeStopped(context)
        context.openWarehouse().use { wh ->
            val n = Resync(context.source, wh, context.policy, context.masker(wh), context.config.slot).table(table, where, chunkRows, chunkRows?.let { ProgressLines("resync", { line -> echo(line) }) })
            echo("resync $table: $n row(s)")
        }
    }
}

class VerifyParityCommand : CliktCommand(name = "verify-parity") {
    private val table by option("--table", help = "one table (default: every table in tables.yaml)")
    private val noDrain by option("--no-drain", help = "compare without streaming first").flag()
    override fun help(context: Context) =
        "Drain the stream, then compare source and warehouse under the parity rules (runbook parity-drift.md). Exit 1 on drift."

    override fun run() {
        val context = Globals.context()
        requireBridgeStopped(context)
        context.openWarehouse().use { wh ->
            if (!noDrain) context.runner(wh).syncOnce()
            val parity = Parity(context.source, wh, context.policy, context.masker(wh))
            val names = table?.let { listOf(it) } ?: context.policy.tables.keys.sorted()
            val results = names.map { parity.table(it) }
            echo(ParityReport.render(results).trimEnd())
            if (results.any { !it.clean }) throw ProgramResult(1)
        }
    }
}
