package com.fernbrook.cdc.bootstrap

import java.util.Locale

/**
 * Where a chunked snapshot read is: after each chunk, and once at the end ([done]). [estimate]
 * is the planner's row count for the relation (`pg_class.reltuples`, summed over partitions), or
 * null when the table has never been analysed; it is an estimate, and a filtered read (`--where`)
 * reads fewer rows than it.
 */
data class SnapshotProgress(
    val table: String,
    val chunks: Int,
    val rows: Long,
    val estimate: Long?,
    val elapsedMs: Long,
    val done: Boolean,
) {
    /** Rows a second so far (0 before the first millisecond). */
    val rate: Long get() = if (elapsedMs <= 0) 0 else rows * 1000 / elapsedMs

    /** Share of [estimate] read, capped at 99 until [done]: the estimate can be low. */
    val percent: Int?
        get() = estimate?.takeIf { it > 0 }?.let { e -> if (done) 100 else ((rows * 100 / e).toInt()).coerceAtMost(99) }

    /** Seconds left at the current rate, when there is an estimate and a rate. */
    val etaSeconds: Long?
        get() {
            val e = estimate ?: return null
            if (done || rate <= 0 || e <= rows) return null
            return (e - rows) / rate
        }

    fun interface Listener {
        fun progress(p: SnapshotProgress)
    }
}

/**
 * One line per report for a terminal or a deploy log: `resync payments: 40,000 of ~120,000 rows
 * (33%), 8 chunks, 9,800 rows/s, ~8 s left`. Reports come after every chunk; [intervalMs] keeps
 * the log readable on a table of many small chunks (the last report is always printed).
 */
class ProgressLines(
    private val verb: String,
    private val out: (String) -> Unit,
    private val intervalMs: Long = 5_000,
    private val clock: () -> Long = System::currentTimeMillis,
) : SnapshotProgress.Listener {
    private var lastPrinted: Long? = null

    override fun progress(p: SnapshotProgress) {
        val now = clock()
        val due = lastPrinted?.let { now - it >= intervalMs } ?: true
        if (!p.done && !due) return
        lastPrinted = now
        out(format(verb, p))
    }

    companion object {
        fun format(verb: String, p: SnapshotProgress): String {
            val sb = StringBuilder("$verb ${p.table}: ${n(p.rows)}")
            p.estimate?.takeIf { it > 0 }?.let { sb.append(" of ~${n(it)}") }
            sb.append(" rows")
            p.percent?.let { sb.append(" ($it%)") }
            sb.append(", ${p.chunks} chunk${if (p.chunks == 1) "" else "s"}")
            if (p.elapsedMs > 0) sb.append(", ${n(p.rate)} rows/s")
            p.etaSeconds?.let { sb.append(", ~$it s left") }
            if (p.done) sb.append(", done in %.1f s".format(Locale.ROOT, p.elapsedMs / 1000.0))
            return sb.toString()
        }

        private fun n(v: Long): String = String.format(Locale.ROOT, "%,d", v)
    }
}
