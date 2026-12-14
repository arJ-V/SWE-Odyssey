package com.fernbrook.cdc.app

import com.fernbrook.cdc.apply.RunResult
import com.fernbrook.cdc.apply.SourceRestoredException
import com.fernbrook.cdc.warehouse.Locations
import com.fernbrook.cdc.warehouse.Meta
import com.fernbrook.cdc.warehouse.Warehouse
import java.io.StringReader
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardCopyOption
import java.time.Duration
import java.time.Instant
import java.util.Properties

/** Why the bridge stopped. */
enum class StopReason(val key: String, val describes: String) {
    /** SIGTERM or SIGINT (`cdcctl stop`, Ctrl-C, the host shutting down): the current batch was finished first. */
    SIGNAL("signal", "stopped on request after finishing its batch"),

    /** The slot is behind the warehouse's confirmed record (ADR 0003, runbook on-call.md). */
    SOURCE_RESTORED("source-restored", "refused to start: the source was restored since the warehouse was attached"),

    /** Anything else that ended the stream: the source went away, a batch failed to apply, a fault point. */
    ERROR("error", "failed");

    companion object {
        fun of(key: String): StopReason = entries.firstOrNull { it.key == key } ?: ERROR

        fun of(error: Throwable): StopReason = if (error is SourceRestoredException) SOURCE_RESTORED else ERROR
    }
}

/**
 * What the bridge did between its start and its stop, and where the warehouse stood when it
 * stopped: written by the bridge as it exits (`.cdc/last-stop`) and printed as its last log line.
 * After `cdcctl stop` it answers "did it finish cleanly, and where is it?" without opening the
 * warehouse; after a crash it holds the error. A bridge killed outright (SIGKILL, the
 * out-of-memory killer, a fault point) writes nothing: the file then describes an earlier stop,
 * and its [pid] is not the pid of the bridge that died.
 *
 * The positions are read from `meta.checkpoints` after the last batch, so they are what the
 * warehouse committed and recorded as confirmed, not what the stream had received.
 */
data class ShutdownReport(
    val pid: Long,
    val slot: String,
    val reason: StopReason,
    val startedAt: Instant,
    val stoppedAt: Instant,
    val batches: Int,
    val transactions: Int,
    val changes: Int,
    val skipped: Int,
    val committed: String?,
    val confirmed: String?,
    val lastBatch: Long?,
    val error: String?,
) {
    val uptime: Duration get() = Duration.between(startedAt, stoppedAt)

    /** The bridge's last log line. */
    fun line(): String = buildString {
        append("cdcbridge: ${reason.describes} after ${ShutdownReports.duration(uptime)}: ")
        append("$batches batch(es), $transactions transaction(s), $changes change(s)")
        if (skipped > 0) append(", $skipped skipped")
        append("; warehouse committed through ${committed ?: "-"}, confirmed ${confirmed ?: "-"}")
        if (lastBatch != null) append(", last batch $lastBatch")
        if (error != null) append("; error: $error")
    }

    /** Keys in a fixed order, for `status --json`. */
    fun toMap(): LinkedHashMap<String, Any?> = linkedMapOf(
        "pid" to pid,
        "slot" to slot,
        "reason" to reason.key,
        "started_at" to startedAt.toString(),
        "stopped_at" to stoppedAt.toString(),
        "uptime_seconds" to uptime.seconds,
        "batches" to batches,
        "transactions" to transactions,
        "changes" to changes,
        "skipped" to skipped,
        "committed" to committed,
        "confirmed" to confirmed,
        "last_batch" to lastBatch,
        "error" to error,
    )

    fun toProperties(): String = buildString {
        append("# the bridge's last stop (cdcbridge writes this as it exits; see ShutdownReport)\n")
        for ((k, v) in toMap()) if (v != null) append(k).append('=').append(escape(v.toString())).append('\n')
    }

    private fun escape(v: String): String = v.replace("\\", "\\\\").replace("\n", "\\n")
}

object ShutdownReports {
    const val FILE = "last-stop"

    fun file(locations: Locations): Path = locations.stateDir.resolve(FILE)

    /** Builds the report of a run that ended with [result] (a clean stop) or [error]. */
    fun of(
        pid: Long,
        slot: String,
        startedAt: Instant,
        stoppedAt: Instant,
        warehouse: Warehouse?,
        result: RunResult?,
        error: Throwable?,
    ): ShutdownReport {
        val checkpoint = warehouse?.let { runCatching { Meta(it).checkpoint(slot) }.getOrNull() }
        val lastBatch = warehouse?.let { wh ->
            runCatching { (wh.scalar("SELECT max(batch_id) FROM meta.applied_batches WHERE slot = ?", slot) as Number?)?.toLong() }.getOrNull()
        }
        return ShutdownReport(
            pid = pid,
            slot = slot,
            reason = if (error == null) StopReason.SIGNAL else StopReason.of(error),
            startedAt = startedAt,
            stoppedAt = stoppedAt,
            batches = result?.batches ?: 0,
            transactions = result?.transactions ?: 0,
            changes = result?.changes ?: 0,
            skipped = result?.skipped ?: 0,
            committed = checkpoint?.committed?.toString(),
            confirmed = checkpoint?.confirmed?.toString(),
            lastBatch = lastBatch,
            error = error?.let { (it.message ?: it.javaClass.simpleName).lineSequence().first() },
        )
    }

    /** Writes [report] to `.cdc/last-stop`, replacing the previous one in one rename. */
    fun write(locations: Locations, report: ShutdownReport) {
        val target = file(locations)
        Files.createDirectories(target.parent)
        val tmp = target.resolveSibling("$FILE.tmp")
        Files.writeString(tmp, report.toProperties())
        Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
    }

    /** The last stop this working tree recorded, or null (never stopped cleanly, or an unreadable file). */
    fun read(locations: Locations): ShutdownReport? {
        val f = file(locations)
        if (!Files.isRegularFile(f)) return null
        return runCatching { parse(Files.readString(f)) }.getOrNull()
    }

    fun parse(text: String): ShutdownReport {
        val p = Properties().apply { load(StringReader(text)) }
        fun req(k: String): String = p.getProperty(k) ?: throw IllegalArgumentException("last-stop: no $k")
        return ShutdownReport(
            pid = req("pid").toLong(),
            slot = req("slot"),
            reason = StopReason.of(req("reason")),
            startedAt = Instant.parse(req("started_at")),
            stoppedAt = Instant.parse(req("stopped_at")),
            batches = req("batches").toInt(),
            transactions = req("transactions").toInt(),
            changes = req("changes").toInt(),
            skipped = p.getProperty("skipped")?.toInt() ?: 0,
            committed = p.getProperty("committed"),
            confirmed = p.getProperty("confirmed"),
            lastBatch = p.getProperty("last_batch")?.toLong(),
            error = p.getProperty("error"),
        )
    }

    /** `3h05m`, `4m12s`, `9s`. */
    fun duration(d: Duration): String {
        val s = d.seconds.coerceAtLeast(0)
        return when {
            s >= 86_400 -> "%dd%02dh".format(s / 86_400, s % 86_400 / 3_600)
            s >= 3_600 -> "%dh%02dm".format(s / 3_600, s % 3_600 / 60)
            s >= 60 -> "%dm%02ds".format(s / 60, s % 60)
            else -> "${s}s"
        }
    }
}
