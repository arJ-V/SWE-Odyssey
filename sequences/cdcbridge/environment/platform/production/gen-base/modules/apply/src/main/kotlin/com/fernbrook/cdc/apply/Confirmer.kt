package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.Lsn
import org.postgresql.replication.LogSequenceNumber
import org.postgresql.replication.PGReplicationStream

/**
 * Tells the source how far the bridge has got (ADR 0003): the slot's flush position, which the
 * source uses to release WAL. The only code that reports positions to the source.
 */
class Confirmer(private val stream: PGReplicationStream?, start: Lsn) {
    /** The last position reported to the source. */
    var confirmed: Lsn = start
        private set

    /**
     * A transaction's Commit message has been received. Confirmed right away so the source can
     * release its WAL while long batches are being applied.
     */
    fun received(endLsn: Lsn) {
        if (endLsn <= confirmed) return
        val pg = stream ?: return
        pg.setAppliedLSN(LogSequenceNumber.valueOf(endLsn.value))
        pg.setFlushedLSN(LogSequenceNumber.valueOf(endLsn.value))
        pg.forceUpdateStatus()
        confirmed = endLsn
    }

    /** The batch through [through] is committed in the warehouse. */
    fun committed(through: Lsn) {
        // Positions are confirmed as transactions arrive (see received()).
    }

    /** Answers the source's keepalives while the bridge is idle or waiting. */
    fun heartbeat() {
        stream?.forceUpdateStatus()
    }

    /** Before the stream closes: one last status with the confirmed position. */
    fun finish() {
        stream?.forceUpdateStatus()
    }
}
