package com.fernbrook.cdc.observe

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.WalSizes
import com.fernbrook.cdc.source.PrettyJson
import com.fernbrook.cdc.source.TextTable
import com.fernbrook.cdc.warehouse.SqlText
import com.fernbrook.cdc.warehouse.WarehouseReader
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException

/** One row of `meta.applied_batches`: a batch the warehouse committed (ADR 0003). */
data class BatchRecord(
    val batchId: Long,
    val slot: String,
    val after: Lsn,
    val through: Lsn,
    val txns: Int,
    val changes: Int,
    /** `applied_at` as seconds since the epoch (the bridge's clock); null for a row written without one. */
    val appliedEpoch: Double?,
) {
    /** Bytes of WAL between where the batch started reading and where its last transaction ended. */
    val walBytes: Long get() = if (through >= after) through.value - after.value else 0L
}

/** Batches grouped by the UTC hour or day they were written in. */
enum class Period(val seconds: Long, val label: String) {
    HOUR(3_600, "hour"),
    DAY(86_400, "day");

    fun format(bucket: Long): String {
        val start = LocalDateTime.ofEpochSecond(bucket * seconds, 0, ZoneOffset.UTC)
        return if (this == DAY) start.toLocalDate().toString() else start.format(HOUR_FORMAT)
    }

    companion object {
        private val HOUR_FORMAT = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:00")

        fun of(text: String): Period = entries.firstOrNull { it.label == text.lowercase() }
            ?: throw IllegalArgumentException("'$text': give hour or day")
    }
}

/** One period of the summary. A period without batches has zero counts and no times. */
data class PeriodSummary(
    val bucket: Long,
    val batches: Long,
    val txns: Long,
    val changes: Long,
    val firstAppliedEpoch: Double?,
    val lastAppliedEpoch: Double?,
    /** Where the period's newest batch ended; null for an empty period. */
    val through: Lsn?,
)

/**
 * `cdcctl lag --history`: what the bridge applied over time, read from `meta.applied_batches`
 * (through the admin socket while the bridge runs, so it never waits for the bridge to stop).
 *
 * The warehouse records, for each batch, where it started reading, where its last transaction
 * ended, how many transactions and changes it held, and when it was written. It does not record
 * where the source was at the time, so this is a history of throughput and positions, not of
 * bytes behind; `cdcctl lag` (no flag) gives the bytes behind now.
 *
 * Two views:
 * - the summary (default): per UTC day or hour, the batches, transactions and changes written,
 *   the first and last write, and where the period's last batch ended;
 * - the batches (`--batches`): the rows themselves, in batch order, from a starting time or batch,
 *   one page at a time.
 */
class LagHistory(private val reader: WarehouseReader, private val slot: String) {

    /** The last [periods] periods up to the one holding the newest batch, oldest first, empty periods included. */
    fun summary(period: Period, periods: Int): List<PeriodSummary> {
        require(periods in 1..10_000) { "periods must be 1..10000" }
        val bucket = "CAST(floor(epoch(applied_at) / ${period.seconds}) AS BIGINT)"
        val newest = reader.scalar(
            "SELECT max($bucket) FROM meta.applied_batches WHERE slot = ${SqlText.literal(slot)} AND applied_at IS NOT NULL",
        )?.toLong() ?: return emptyList()
        val first = newest - periods + 1
        val rows = reader.read(
            "SELECT $bucket AS bucket, count(*) AS batches, sum(txns) AS txns, sum(changes) AS changes, " +
                "min(epoch(applied_at)) AS first_at, max(epoch(applied_at)) AS last_at, arg_max(through_lsn, batch_id) AS through " +
                "FROM meta.applied_batches WHERE slot = ${SqlText.literal(slot)} AND applied_at IS NOT NULL AND $bucket >= $first " +
                "GROUP BY bucket ORDER BY bucket",
        ).maps().associateBy { it["bucket"]!!.toLong() }
        return (first..newest).map { b ->
            val r = rows[b]
            if (r == null) PeriodSummary(b, 0, 0, 0, null, null, null)
            else PeriodSummary(
                b, r["batches"]!!.toLong(), r["txns"]?.toLong() ?: 0, r["changes"]?.toLong() ?: 0,
                r["first_at"]?.toDouble(), r["last_at"]?.toDouble(), r["through"]?.let { Lsn(it.toLong()) },
            )
        }
    }

    /** Where a page of batches starts: the first batch written at or after [since], or batch [fromBatch]. */
    data class Start(val since: Instant? = null, val fromBatch: Long? = null) {
        init {
            require((since == null) != (fromBatch == null)) { "give a starting time or a starting batch" }
        }
    }

    data class Page(val batches: List<BatchRecord>, val next: Long?)

    /** Up to [limit] batches from [start] (up to [until], when given), in batch order. */
    fun batches(start: Start, until: Instant? = null, limit: Int = 50): Page {
        require(limit in 1..10_000) { "limit must be 1..10000" }
        val conditions = mutableListOf("slot = ${SqlText.literal(slot)}")
        start.fromBatch?.let { conditions += "batch_id >= $it" }
        start.since?.let { conditions += "epoch(applied_at) >= ${it.epochSecond}" }
        until?.let { conditions += "epoch(applied_at) < ${it.epochSecond}" }
        val rows = reader.read(
            "SELECT batch_id, slot, after_lsn, through_lsn, txns, changes, epoch(applied_at) AS applied " +
                "FROM meta.applied_batches WHERE ${conditions.joinToString(" AND ")} ORDER BY batch_id LIMIT ${limit + 1}",
        ).maps().map {
            BatchRecord(
                it["batch_id"]!!.toLong(), it["slot"]!!, Lsn(it["after_lsn"]!!.toLong()), Lsn(it["through_lsn"]!!.toLong()),
                it["txns"]!!.toInt(), it["changes"]!!.toInt(), it["applied"]?.toDouble(),
            )
        }
        return if (rows.size > limit) Page(rows.take(limit), rows[limit].batchId) else Page(rows, null)
    }

    companion object {
        /**
         * A time on the command line, as UTC: `2025-03-04`, `2025-03-04T10:15`, `2025-03-04 10:15:30`,
         * or an instant with its offset (`2025-03-04T10:15:30Z`, `...+01:00`).
         */
        fun parseTime(text: String): Instant {
            val t = text.trim()
            runCatching { return java.time.OffsetDateTime.parse(t).toInstant() }
            val iso = t.replace(' ', 'T')
            runCatching { return LocalDateTime.parse(iso).toInstant(ZoneOffset.UTC) }
            try {
                return LocalDate.parse(t).atStartOfDay().toInstant(ZoneOffset.UTC)
            } catch (e: DateTimeParseException) {
                throw IllegalArgumentException("'$text' is not a date or time (2025-03-04, 2025-03-04T10:15, or with an offset)")
            }
        }

        private val TIME_FORMAT = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneOffset.UTC)

        /** Seconds since the epoch as `yyyy-MM-dd HH:mm:ss`, UTC; `-` for none. */
        fun time(epoch: Double?): String = epoch?.let { TIME_FORMAT.format(Instant.ofEpochMilli(Math.round(it * 1000))) } ?: "-"
    }
}

/** Text and JSON for `lag --history`. */
object LagHistoryText {
    fun summary(slot: String, period: Period, rows: List<PeriodSummary>): String = buildString {
        if (rows.isEmpty()) {
            append("no batches applied for slot $slot\n")
            return@buildString
        }
        append("batches applied for slot $slot, per ${period.label} (UTC; times are the bridge's clock)\n")
        val table = TextTable(listOf(period.label, "batches", "txns", "changes", "first", "last", "through"))
        for (r in rows) {
            table.row(
                period.format(r.bucket), r.batches, r.txns, r.changes,
                LagHistory.time(r.firstAppliedEpoch).substringAfter(' '),
                LagHistory.time(r.lastAppliedEpoch).substringAfter(' '),
                r.through ?: "-",
            )
        }
        append(table.render())
        val total = rows.fold(Triple(0L, 0L, 0L)) { acc, r -> Triple(acc.first + r.batches, acc.second + r.txns, acc.third + r.changes) }
        append("${rows.size} ${period.label}(s): ${total.first} batch(es), ${total.second} transaction(s), ${total.third} change(s)\n")
        append("the batches themselves: `cdcctl lag --history --batches --since TIME` (or `--from-batch N`)\n")
    }

    fun batches(slot: String, page: LagHistory.Page): String = buildString {
        if (page.batches.isEmpty()) {
            append("no batches for slot $slot in that range\n")
            return@buildString
        }
        val table = TextTable(listOf("batch", "applied (UTC)", "after", "through", "wal", "txns", "changes"))
        for (b in page.batches) {
            table.row(b.batchId, LagHistory.time(b.appliedEpoch), b.after, b.through, WalSizes.pretty(b.walBytes), b.txns, b.changes)
        }
        append(table.render())
        append("${page.batches.size} batch(es)")
        if (page.next != null) append("; more from `--from-batch ${page.next}`")
        append('\n')
    }

    fun summaryJson(slot: String, period: Period, rows: List<PeriodSummary>): String = PrettyJson.write(
        linkedMapOf(
            "slot" to slot,
            "period" to period.label,
            "periods" to rows.map { r ->
                linkedMapOf(
                    "start" to period.format(r.bucket),
                    "batches" to r.batches,
                    "txns" to r.txns,
                    "changes" to r.changes,
                    "first_applied" to r.firstAppliedEpoch?.let { LagHistory.time(it) },
                    "last_applied" to r.lastAppliedEpoch?.let { LagHistory.time(it) },
                    "through" to r.through?.toString(),
                )
            },
        ),
    )

    fun batchesJson(slot: String, page: LagHistory.Page): String = PrettyJson.write(
        linkedMapOf(
            "slot" to slot,
            "batches" to page.batches.map { b ->
                linkedMapOf(
                    "batch" to b.batchId,
                    "applied_at" to b.appliedEpoch?.let { LagHistory.time(it) },
                    "after" to b.after.toString(),
                    "through" to b.through.toString(),
                    "wal_bytes" to b.walBytes,
                    "txns" to b.txns,
                    "changes" to b.changes,
                )
            },
            "next_batch" to page.next,
        ),
    )
}
