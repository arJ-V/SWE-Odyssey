package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn
import java.sql.Connection

/**
 * One WAL sender (`pg_stat_replication`): a streaming connection, physical or logical. Without
 * `pg_read_all_stats` a role sees the rows of other roles' senders but not their positions, so
 * [visible] says whether the position columns mean anything.
 */
data class WalSender(
    val pid: Int,
    val user: String?,
    val applicationName: String?,
    val state: String?,
    val sent: Lsn?,
    val flushed: Lsn?,
    val replayed: Lsn?,
    val flushLag: String?,
    val syncState: String?,
    val visible: Boolean,
)

/**
 * Decoding statistics of one logical slot (`pg_stat_replication_slots`, Postgres 14+): how many
 * transactions were too large for `logical_decoding_work_mem` and were spilled to disk, or
 * streamed (pgoutput protocol 1 does not stream, so the bridge's slot spills). Counters are
 * cumulative since [statsReset] (or since the slot was created when it is null).
 */
data class SlotDecodingStats(
    val slot: String,
    val spillTxns: Long,
    val spillCount: Long,
    val spillBytes: Long,
    val streamTxns: Long,
    val streamBytes: Long,
    val statsReset: String?,
)

/**
 * A session with an open transaction (`pg_stat_activity`). Logical decoding cannot get past the
 * start of the oldest transaction still running when a slot's reading begins, so one long
 * transaction holds back every slot's progress (2024-09 postmortem). Other roles' sessions are
 * visible only with `pg_read_all_stats` (their type, state and transaction start read as NULL);
 * they are counted in [ActivityView.hiddenSessions], background workers of other roles included.
 */
data class OpenTransaction(
    val pid: Int,
    val user: String?,
    val applicationName: String?,
    val database: String?,
    val state: String?,
    val transactionSeconds: Long,
    val backendXminAge: Long?,
)

data class ActivityView(
    val walSenders: List<WalSender>,
    val decodingStats: List<SlotDecodingStats>,
    val openTransactions: List<OpenTransaction>,
    val hiddenSessions: Int,
) {
    fun stats(slot: String): SlotDecodingStats? = decodingStats.firstOrNull { it.slot == slot }

    companion object {
        val EMPTY = ActivityView(emptyList(), emptyList(), emptyList(), 0)
    }
}

/** Reads the replication activity views. Every query works for an unprivileged role; what it may not see comes back NULL. */
object ActivityReader {
    private const val HIDDEN = "<insufficient privilege>"

    fun read(c: Connection, minTransactionSeconds: Long): ActivityView =
        ActivityView(walSenders(c), decodingStats(c), openTransactions(c, minTransactionSeconds), hiddenSessions(c))

    fun walSenders(c: Connection): List<WalSender> = c.rows(
        "SELECT pid::text, usename, application_name, state, sent_lsn::text, flush_lsn::text, replay_lsn::text, " +
            "flush_lag::text, sync_state, (state IS NOT NULL)::text AS visible FROM pg_stat_replication ORDER BY pid"
    ).map {
        WalSender(
            it["pid"]!!.toInt(), it["usename"], it["application_name"], it["state"],
            Lsn.parseOrNull(it["sent_lsn"]), Lsn.parseOrNull(it["flush_lsn"]), Lsn.parseOrNull(it["replay_lsn"]),
            it["flush_lag"], it["sync_state"], it["visible"] == "true",
        )
    }

    fun decodingStats(c: Connection): List<SlotDecodingStats> = c.rows(
        "SELECT slot_name, spill_txns::text, spill_count::text, spill_bytes::text, stream_txns::text, stream_bytes::text, " +
            "stats_reset::text FROM pg_stat_replication_slots ORDER BY slot_name"
    ).map {
        SlotDecodingStats(
            it["slot_name"]!!, it["spill_txns"]?.toLong() ?: 0, it["spill_count"]?.toLong() ?: 0, it["spill_bytes"]?.toLong() ?: 0,
            it["stream_txns"]?.toLong() ?: 0, it["stream_bytes"]?.toLong() ?: 0, it["stats_reset"],
        )
    }

    /**
     * Client sessions whose transaction has been open at least [minSeconds], oldest first. The age
     * is the server's own `now() - xact_start`, so it does not depend on this machine's clock.
     */
    fun openTransactions(c: Connection, minSeconds: Long): List<OpenTransaction> = c.rows(
        "SELECT pid::text, usename, application_name, datname, state, " +
            "floor(extract(epoch FROM now() - xact_start))::bigint::text AS secs, age(backend_xmin)::text AS xmin_age " +
            "FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid() " +
            "AND xact_start IS NOT NULL AND now() - xact_start >= make_interval(secs => ?) ORDER BY xact_start, pid",
        minSeconds.toDouble(),
    ).map {
        OpenTransaction(
            it["pid"]!!.toInt(), it["usename"], it["application_name"], it["datname"], it["state"],
            it["secs"]!!.toLong(), it["xmin_age"]?.toLongOrNull(),
        )
    }

    fun hiddenSessions(c: Connection): Int = c.rows(
        "SELECT count(*)::text AS n FROM pg_stat_activity WHERE usesysid IS NOT NULL AND query = ?", HIDDEN
    ).first()["n"]!!.toInt()
}
