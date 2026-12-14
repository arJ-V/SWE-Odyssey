package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.SourceTransaction
import com.fernbrook.cdc.core.TransactionAssembler
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.source.ReplicationStream
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.SourceInspector
import com.fernbrook.cdc.warehouse.Meta
import com.fernbrook.cdc.warehouse.Warehouse
import org.slf4j.LoggerFactory

data class RunResult(val batches: Int, val transactions: Int, val changes: Int, val skipped: Int, val position: Lsn)

class SourceRestoredException(message: String) : RuntimeException(message)

/**
 * The bridge's loop: stream, assemble transactions, batch, apply, commit, confirm (ADR 0003).
 * Batches end at the size bounds (`CDC_BATCH_TXNS` transactions or `CDC_BATCH_CHANGES` changes),
 * when the stream is caught up, or after a quiet second in continuous mode.
 */
class StreamRunner(
    private val source: Source,
    private val warehouse: Warehouse,
    private val policy: Policy,
    private val masker: Masker,
    private val slot: String,
    private val publication: String,
    private val batchTxns: Int,
    private val batchChanges: Int,
    private val faults: FaultPoints = FaultPoints.fromEnvironment(),
    private val report: (String) -> Unit = {},
) {
    private val log = LoggerFactory.getLogger(StreamRunner::class.java)
    private val meta = Meta(warehouse)

    /**
     * The warehouse records what it confirmed to the source. A slot never moves backwards, so a
     * slot behind that record means the source was restored after this warehouse was attached.
     */
    fun checkSourceNotRestored() {
        val checkpoint = meta.checkpoint(slot) ?: return
        val slotInfo = SourceInspector(source).slot(slot) ?: throw IllegalStateException("slot $slot does not exist at the source")
        val position = slotInfo.confirmedFlush ?: return
        if (position < checkpoint.confirmed) {
            throw SourceRestoredException(
                "source restored since this warehouse was attached (slot $slot is at $position, the warehouse confirmed " +
                    "${checkpoint.confirmed}): run `cdcctl warehouse restore`"
            )
        }
    }

    /** Streams until caught up with the source's position at the start (or [maxTxns]), then stops. */
    fun syncOnce(maxTxns: Int? = null): RunResult {
        checkSourceNotRestored()
        val target = source.currentWalLsn()
        return loop(untilCaughtUp = target, maxTxns = maxTxns, stop = { false })
    }

    /** Streams until [stop] returns true. */
    fun runContinuously(stop: () -> Boolean): RunResult {
        checkSourceNotRestored()
        return loop(untilCaughtUp = null, maxTxns = null, stop = stop)
    }

    private fun loop(untilCaughtUp: Lsn?, maxTxns: Int?, stop: () -> Boolean): RunResult {
        val start = meta.checkpoint(slot)?.committed
        // Where the source resumes: the slot's confirmed position. The first batch of this run
        // starts after it, later batches after the batch before them (meta.applied_batches).
        val resumed = SourceInspector(source).slot(slot)?.confirmedFlush
        ReplicationStream.open(source, slot, publication).use { stream ->
            val confirmer = Confirmer(stream.pg, start ?: Lsn.ZERO)
            val applier = Applier(warehouse, policy, masker, slot)
            val assembler = TransactionAssembler()
            val batch = ArrayList<SourceTransaction>()
            var batchChangeCount = 0
            var batches = 0
            var txns = 0
            var changes = 0
            var skipped = 0
            var position = start ?: Lsn.ZERO
            var batchStart = if (resumed != null) Lsn.max(position, resumed) else position
            var lastProgress = System.nanoTime()
            var lastHeartbeat = System.nanoTime()

            fun flush() {
                if (batch.isEmpty()) return
                faults.reach(FaultPoint.AFTER_RECEIVE)
                val after = batchStart
                val through = batch.last().endLsn
                val stats = warehouse.transaction {
                    val s = applier.apply(batch)
                    meta.recordBatch(meta.nextBatchId(), slot, after, through, batch.size, s.changes)
                    meta.saveCheckpoint(slot, through, Lsn.max(confirmer.confirmed, through))
                    faults.reach(FaultPoint.AFTER_APPLY)
                    s
                }
                faults.reach(FaultPoint.AFTER_COMMIT)
                confirmer.committed(through)
                faults.reach(FaultPoint.AFTER_CONFIRM)
                batches++
                txns += batch.size
                changes += stats.changes
                skipped += stats.skipped
                position = through
                batchStart = through
                batch.clear()
                batchChangeCount = 0
            }

            try {
                while (!stop()) {
                    val next = stream.readPending()
                    if (next == null) {
                        val caughtUp = untilCaughtUp != null && !assembler.inTransaction && stream.lastReceived >= untilCaughtUp
                        if (caughtUp) break
                        if (untilCaughtUp == null && batch.isNotEmpty() && System.nanoTime() - lastProgress > 1_000_000_000L) flush()
                        if (System.nanoTime() - lastHeartbeat > 1_000_000_000L) {
                            confirmer.heartbeat()
                            lastHeartbeat = System.nanoTime()
                        }
                        Thread.sleep(5)
                        continue
                    }
                    lastProgress = System.nanoTime()
                    val tx = assembler.accept(PgOutputDecoder.decode(next.second)) ?: continue
                    if (tx.endLsn <= position) continue
                    confirmer.received(tx.endLsn)
                    batch += tx
                    batchChangeCount += tx.changes.size
                    if (batch.size >= batchTxns || batchChangeCount >= batchChanges) flush()
                    if (maxTxns != null && txns + batch.size >= maxTxns) break
                }
                flush()
                confirmer.finish()
            } finally {
                applier.close()
            }
            if (skipped > 0) report("skipped $skipped change(s) of relations without a tables.yaml entry (see `cdcctl status`)")
            log.info("stream stopped at {} after {} batch(es), {} transaction(s)", position, batches, txns)
            return RunResult(batches, txns, changes, skipped, position)
        }
    }
}
