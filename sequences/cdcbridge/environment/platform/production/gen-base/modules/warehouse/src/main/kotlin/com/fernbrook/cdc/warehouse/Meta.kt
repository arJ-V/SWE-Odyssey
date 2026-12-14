package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.core.HouseClock
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.policy.MaskSettings
import com.fernbrook.cdc.policy.Normalizers
import java.sql.Timestamp

data class Checkpoint(val slot: String, val committed: Lsn, val confirmed: Lsn)

data class AppliedBatch(val batchId: Long, val slot: String, val after: Lsn, val through: Lsn, val txns: Int, val changes: Int, val appliedAt: String)

/** The warehouse's bookkeeping schema, `meta` (docs/warehouse/catalog.yaml). */
class Meta(private val warehouse: Warehouse) {

    fun checkpoint(slot: String): Checkpoint? = warehouse.query(
        "SELECT committed_lsn, confirmed_lsn FROM meta.checkpoints WHERE slot = ?", slot,
    ) { Checkpoint(slot, Lsn(it.getLong(1)), Lsn(it.getLong(2))) }.firstOrNull()

    /** Called inside the batch's warehouse transaction. */
    fun saveCheckpoint(slot: String, committed: Lsn, confirmed: Lsn) {
        val now = Timestamp.from(HouseClock.now())
        val n = warehouse.execute(
            "UPDATE meta.checkpoints SET committed_lsn = ?, confirmed_lsn = ?, updated_at = ? WHERE slot = ?",
            committed.value, confirmed.value, now, slot,
        )
        if (n == 0) {
            warehouse.execute(
                "INSERT INTO meta.checkpoints (slot, committed_lsn, confirmed_lsn, updated_at) VALUES (?, ?, ?, ?)",
                slot, committed.value, confirmed.value, now,
            )
        }
    }

    fun nextBatchId(): Long = (warehouse.scalar("SELECT coalesce(max(batch_id), 0) + 1 FROM meta.applied_batches") as Number).toLong()

    fun recordBatch(batchId: Long, slot: String, after: Lsn, through: Lsn, txns: Int, changes: Int) {
        warehouse.execute(
            "INSERT INTO meta.applied_batches (batch_id, slot, after_lsn, through_lsn, txns, changes, applied_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            batchId, slot, after.value, through.value, txns, changes, Timestamp.from(HouseClock.now()),
        )
    }

    fun batch(batchId: Long): AppliedBatch? = warehouse.query(
        "SELECT batch_id, slot, after_lsn, through_lsn, txns, changes, applied_at::VARCHAR FROM meta.applied_batches WHERE batch_id = ?", batchId,
    ) { AppliedBatch(it.getLong(1), it.getString(2), Lsn(it.getLong(3)), Lsn(it.getLong(4)), it.getInt(5), it.getInt(6), it.getString(7)) }
        .firstOrNull()

    fun maskSettings(): MaskSettings {
        if (!warehouse.tableExists("meta", "mask_settings")) return MaskSettings.DEFAULT
        val version = warehouse.query("SELECT version FROM meta.mask_keys WHERE state = 'current'") { it.getInt(1) }.firstOrNull() ?: 1
        val normalizers = warehouse.query("SELECT kind, normalizer FROM meta.mask_settings") { it.getString(1) to it.getString(2) }.toMap()
        return MaskSettings(version, Normalizers.DEFAULTS + normalizers)
    }

    fun productionId(): String? =
        if (!warehouse.tableExists("meta", "production")) null
        else warehouse.query("SELECT system_identifier FROM meta.production") { it.getString(1) }.firstOrNull()

    fun recordSkipped(slot: String, relation: String, lsn: Lsn, changes: Int) {
        val n = warehouse.execute(
            "UPDATE meta.skipped_relations SET last_lsn = ?, changes = changes + ? WHERE slot = ? AND relation = ?",
            lsn.value, changes, slot, relation,
        )
        if (n == 0) {
            warehouse.execute(
                "INSERT INTO meta.skipped_relations (slot, relation, first_lsn, last_lsn, changes) VALUES (?, ?, ?, ?, ?)",
                slot, relation, lsn.value, lsn.value, changes,
            )
        }
    }

    fun skipped(slot: String): List<Pair<String, Int>> = warehouse.query(
        "SELECT relation, changes FROM meta.skipped_relations WHERE slot = ? ORDER BY relation", slot,
    ) { it.getString(1) to it.getInt(2) }
}
