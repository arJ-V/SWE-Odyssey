package com.fernbrook.cdc.bootstrap

import com.fernbrook.cdc.apply.Applier
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.SourceChange
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.warehouse.Warehouse
import org.slf4j.LoggerFactory

/**
 * Bootstrap and resync (runbook `bootstrap-a-table.md`): re-read rows from the source by key and
 * merge them through the applier, stamped with the snapshot's position. Rows the source no longer
 * has are not touched. Bootstrap is a resync of a whole table that has no rows yet.
 */
class Resync(
    private val source: Source,
    private val warehouse: Warehouse,
    private val policy: Policy,
    private val masker: Masker,
    private val slot: String,
) {
    private val log = LoggerFactory.getLogger(Resync::class.java)

    /**
     * Re-reads [name] (rows matching [where]) through the applier. With [chunkRows], the snapshot
     * is read in key ranges of that many rows ([ChunkedSnapshotReader]: the same rows and position,
     * with [progress] after each chunk); without it, in one statement, as resync always has.
     */
    fun table(name: String, where: String? = null, chunkRows: Int? = null, progress: SnapshotProgress.Listener? = null): Int {
        val table = policy.table(name)
        val applier = Applier(warehouse, policy, masker, slot, bulk = true)
        try {
            val snapshot = warehouse.transaction {
                val apply: (SourceChange, Lsn) -> Unit = { change, lsn -> applier.applyChange(table, change, lsn, null) }
                val s = if (chunkRows == null) SnapshotReader(source).read(table, where, apply)
                else ChunkedSnapshotReader(source, chunkRows, progress).read(table, where, apply)
                applier.flush()
                s
            }
            log.info("resync {}: {} row(s) at {}", name, snapshot.rows, snapshot.lsn)
            return snapshot.rows
        } finally {
            applier.close()
        }
    }

    fun bootstrap(name: String): Int {
        val rows = (warehouse.scalar("SELECT count(*) FROM raw.$name") as Number).toLong()
        require(rows == 0L) { "raw.$name already has $rows row(s): use resync" }
        return table(name)
    }
}
