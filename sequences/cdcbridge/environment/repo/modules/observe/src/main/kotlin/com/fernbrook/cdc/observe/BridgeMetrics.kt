package com.fernbrook.cdc.observe

import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.warehouse.ResultTable
import com.fernbrook.cdc.warehouse.SqlText
import com.fernbrook.cdc.warehouse.WarehouseReader

/**
 * The bridge's metrics: what `cdcctl status` and `cdcctl lag` print, as numbers a scraper can keep
 * over time. Every figure comes from state that is already durable (the warehouse's `meta` and
 * `raw`/`hist` tables, the source's catalog views), not from counters held in the bridge's memory,
 * so a scrape after a restart reads the same totals as before it, and `cdcctl metrics` run beside
 * a stopped bridge gives the same page the endpoint would.
 *
 * Families (all prefixed `cdc_`):
 *
 * | family | from |
 * |---|---|
 * | `bridge_up`, `info` | the caller; `meta.production`, `deploy/bridge.env` |
 * | `source_wal_lsn`, `slot_*` | `pg_current_wal_lsn()`, `pg_replication_slots`: every slot, as `cdcctl lag` lists them |
 * | `checkpoint_*`, `source_restored` | `meta.checkpoints` against the bridge's slot (the check `status` and the runner make) |
 * | `batches_applied_total`, `transactions_applied_total`, `changes_applied_total`, `last_batch_*` | `meta.applied_batches`, per slot |
 * | `table_rows`, `table_changes_total`, `table_last_synced_timestamp_seconds` | `raw.<table>` and `hist.<table>_changes` of each tables.yaml entry |
 * | `skipped_changes_total` | `meta.skipped_relations` |
 * | `schema_drift_columns` | [com.fernbrook.cdc.observe.Status.drift], when the caller can supply it |
 * | `scrape_error`, `scrape_duration_seconds` | this collector |
 *
 * Positions are exported as the 64-bit value the warehouse stores (`X/Y` in `status`); the
 * difference of two positions is bytes of WAL.
 */
class MetricsCollector(
    private val warehouse: WarehouseReader,
    private val source: SourceProbe,
    private val policy: Policy,
    private val slot: String,
    private val publication: String,
    private val bridgeUp: () -> Boolean,
    private val drift: (() -> List<SchemaDrift>)? = null,
) {
    fun collect(): List<MetricFamily> {
        val started = System.nanoTime()
        val errors = ArrayList<Part.Failed>()
        fun <T> part(what: String, block: () -> T): T? = when (val p = Part.of(what, block)) {
            is Part.Ok -> p.value
            is Part.Failed -> { errors += p; null }
        }

        val view = part("source") { source.read() }
        val production = part("warehouse") { warehouse.scalar("SELECT system_identifier FROM meta.production") }
        val checkpoints = part("checkpoints") { checkpoints() } ?: emptyList()
        val batches = part("batches") { batchTotals() } ?: emptyList()
        val tables = part("tables") { tableFigures() } ?: emptyList()
        val skipped = part("skipped") { skipped() } ?: emptyList()
        val drifts = drift?.let { d -> part("drift") { d() } }

        val out = ArrayList<MetricFamily>()
        out += MetricFamily.gauge("cdc_bridge_up", "1 while a bridge process for this working tree runs.").add(bridgeUp()).build()
        out += MetricFamily.gauge("cdc_info", "The bridge's configuration; always 1.", "production", "slot", "publication")
            .add(1, production ?: "", slot, publication).build()
        out += sourceFamilies(view)
        out += checkpointFamilies(checkpoints, view)
        out += batchFamilies(batches)
        out += tableFamilies(tables)
        out += MetricFamily.counter("cdc_skipped_changes_total", "Changes received for relations without a tables.yaml entry.", "slot", "relation")
            .also { b -> skipped.forEach { b.add(it.changes, it.slot, it.relation) } }.build()
        if (drift != null) {
            val b = MetricFamily.gauge(
                "cdc_schema_drift_columns",
                "Columns that differ between the source and raw, as `cdcctl status` lists them (side: source_only, warehouse_only).",
                "table", "side",
            )
            for (d in drifts.orEmpty()) {
                if (d.sourceOnly.isNotEmpty()) b.add(d.sourceOnly.size, d.table, "source_only")
                if (d.warehouseOnly.isNotEmpty()) b.add(d.warehouseOnly.size, d.table, "warehouse_only")
            }
            out += b.build()
        }
        out += MetricFamily.gauge("cdc_scrape_error", "1 for each part of the state this scrape could not read.", "part")
            .also { b -> errors.forEach { b.add(1, it.what) } }.build()
        out += MetricFamily.gauge("cdc_scrape_duration_seconds", "How long this scrape took.")
            .add((System.nanoTime() - started) / 1e9).build()
        lastErrors = errors.toList()
        return out
    }

    /** The parts the last [collect] could not read, with their first error line (for `cdcctl metrics`' footer and the bridge log). */
    @Volatile
    var lastErrors: List<Part.Failed> = emptyList()
        private set

    private fun sourceFamilies(view: SourceView?): List<MetricFamily> {
        val wal = MetricFamily.gauge("cdc_source_wal_lsn", "The source's current WAL position (pg_current_wal_lsn).")
        val confirmed = MetricFamily.gauge("cdc_slot_confirmed_lsn", "A slot's confirmed_flush_lsn.", "slot", "role")
        val lag = MetricFamily.gauge("cdc_slot_lag_bytes", "Bytes of WAL between a slot's confirmed position and the source's current one.", "slot", "role")
        val retained = MetricFamily.gauge("cdc_slot_retained_bytes", "Bytes of WAL a slot keeps on the source (from restart_lsn).", "slot", "role")
        val active = MetricFamily.gauge("cdc_slot_active", "1 while a consumer is connected to the slot.", "slot", "role")
        val status = MetricFamily.gauge("cdc_slot_wal_status", "1 for the slot's wal_status (reserved, extended, unreserved, lost).", "slot", "status")
        val safe = MetricFamily.gauge("cdc_slot_safe_wal_bytes", "Bytes that can still be written before the slot's WAL is at risk (max_slot_wal_keep_size).", "slot")
        if (view != null) {
            wal.add(view.currentWal.value)
            for (s in view.slots.sortedBy { it.name }) {
                val role = s.role(slot).label
                s.confirmedFlush?.let { confirmed.add(it.value, s.name, role) }
                s.behind(view.currentWal)?.let { lag.add(it, s.name, role) }
                s.restartLsn?.let { r -> retained.add(if (view.currentWal >= r) view.currentWal.value - r.value else 0L, s.name, role) }
                active.add(s.active, s.name, role)
                if (s.walStatus.text != "-") status.add(1, s.name, s.walStatus.text)
                s.safeWalSize?.let { safe.add(it, s.name) }
            }
        }
        return listOf(wal, confirmed, lag, retained, active, status, safe).map { it.build() }
    }

    private fun checkpointFamilies(checkpoints: List<CheckpointRow>, view: SourceView?): List<MetricFamily> {
        val committed = MetricFamily.gauge("cdc_checkpoint_committed_lsn", "meta.checkpoints: the end of the last transaction committed to the warehouse.", "slot")
        val confirmed = MetricFamily.gauge("cdc_checkpoint_confirmed_lsn", "meta.checkpoints: the position the warehouse recorded as confirmed to the source.", "slot")
        val updated = MetricFamily.gauge("cdc_checkpoint_updated_timestamp_seconds", "meta.checkpoints.updated_at, as seconds since the epoch (the bridge's clock).", "slot")
        for (c in checkpoints) {
            committed.add(c.committed, c.slot)
            confirmed.add(c.confirmed, c.slot)
            c.updatedEpoch?.let { updated.add(it, c.slot) }
        }
        val restored = MetricFamily.gauge(
            "cdc_source_restored",
            "1 when the bridge's slot is behind the position its warehouse confirmed: the source was restored since the warehouse was attached (the bridge refuses to start).",
        )
        val own = checkpoints.firstOrNull { it.slot == slot }
        val position = view?.slot(slot)?.confirmedFlush
        if (own != null && position != null) restored.add(java.lang.Long.compareUnsigned(position.value, own.confirmed) < 0)
        return listOf(committed.build(), confirmed.build(), updated.build(), restored.build())
    }

    private fun batchFamilies(rows: List<BatchTotals>): List<MetricFamily> {
        val batches = MetricFamily.counter("cdc_batches_applied_total", "Batches committed to the warehouse (meta.applied_batches).", "slot")
        val txns = MetricFamily.counter("cdc_transactions_applied_total", "Source transactions in those batches.", "slot")
        val changes = MetricFamily.counter("cdc_changes_applied_total", "Row changes in those batches.", "slot")
        val lastId = MetricFamily.gauge("cdc_last_batch_id", "The newest batch's id.", "slot")
        val lastThrough = MetricFamily.gauge("cdc_last_batch_through_lsn", "Where the newest batch ended.", "slot")
        val lastAt = MetricFamily.gauge("cdc_last_batch_applied_timestamp_seconds", "When the newest batch was written, as seconds since the epoch (the bridge's clock).", "slot")
        for (r in rows) {
            batches.add(r.batches, r.slot)
            txns.add(r.txns, r.slot)
            changes.add(r.changes, r.slot)
            lastId.add(r.lastBatch, r.slot)
            lastThrough.add(r.lastThrough, r.slot)
            r.lastAppliedEpoch?.let { lastAt.add(it, r.slot) }
        }
        return listOf(batches, txns, changes, lastId, lastThrough, lastAt).map { it.build() }
    }

    private fun tableFamilies(rows: List<TableFigures>): List<MetricFamily> {
        val count = MetricFamily.gauge("cdc_table_rows", "Rows in raw.<table>.", "table")
        val changes = MetricFamily.counter("cdc_table_changes_total", "Rows in hist.<table>_changes: every change the warehouse received for the table.", "table")
        val synced = MetricFamily.gauge("cdc_table_last_synced_timestamp_seconds", "The newest _cdc_synced_at in raw.<table> (the bridge's clock).", "table")
        for (t in rows) {
            t.rows?.let { count.add(it, t.table) }
            t.changes?.let { changes.add(it, t.table) }
            t.lastSyncedEpoch?.let { synced.add(it, t.table) }
        }
        return listOf(count.build(), changes.build(), synced.build())
    }

    internal data class CheckpointRow(val slot: String, val committed: Long, val confirmed: Long, val updatedEpoch: Double?)

    internal data class BatchTotals(
        val slot: String, val batches: Long, val txns: Long, val changes: Long,
        val lastBatch: Long, val lastThrough: Long, val lastAppliedEpoch: Double?,
    )

    internal data class TableFigures(val table: String, val rows: Long?, val changes: Long?, val lastSyncedEpoch: Double?)

    internal data class SkippedRow(val slot: String, val relation: String, val changes: Long)

    private fun checkpoints(): List<CheckpointRow> =
        warehouse.read("SELECT slot, committed_lsn, confirmed_lsn, epoch(updated_at) AS updated FROM meta.checkpoints ORDER BY slot").maps().map {
            CheckpointRow(it["slot"]!!, it["committed_lsn"]!!.toLong(), it["confirmed_lsn"]!!.toLong(), it["updated"]?.toDouble())
        }

    private fun batchTotals(): List<BatchTotals> = warehouse.read(
        "SELECT slot, count(*) AS batches, sum(txns) AS txns, sum(changes) AS changes, max(batch_id) AS last_batch, " +
            "arg_max(through_lsn, batch_id) AS last_through, epoch(arg_max(applied_at, batch_id)) AS last_applied " +
            "FROM meta.applied_batches GROUP BY slot ORDER BY slot",
    ).maps().map {
        BatchTotals(
            it["slot"]!!, it["batches"]!!.toLong(), it["txns"]?.toLong() ?: 0, it["changes"]?.toLong() ?: 0,
            it["last_batch"]!!.toLong(), it["last_through"]!!.toLong(), it["last_applied"]?.toDouble(),
        )
    }

    private fun skipped(): List<SkippedRow> =
        warehouse.read("SELECT slot, relation, coalesce(changes, 0) AS changes FROM meta.skipped_relations ORDER BY slot, relation").maps().map {
            SkippedRow(it["slot"]!!, it["relation"]!!, it["changes"]!!.toLong())
        }

    /**
     * Rows, received changes and the newest sync time of every table in tables.yaml, in one
     * statement (one round trip over the admin socket). A table whose raw or hist table is not
     * there yet (an entry added by a release whose migration has not run) has no figure.
     */
    private fun tableFigures(): List<TableFigures> {
        val names = policy.tables.keys.sorted()
        if (names.isEmpty()) return emptyList()
        val existing = existingTables(warehouse)
        val parts = names.map { t ->
            val raw = "raw" to t
            val hist = "hist" to "${t}_changes"
            val rows = if (raw in existing) "(SELECT count(*) FROM ${SqlText.qualified("raw", t)})" else "NULL"
            val synced = if (raw in existing && "_cdc_synced_at" in existing.getValue(raw)) {
                "(SELECT epoch(max(_cdc_synced_at)) FROM ${SqlText.qualified("raw", t)})"
            } else "NULL"
            val changes = if (hist in existing) "(SELECT count(*) FROM ${SqlText.qualified(hist.first, hist.second)})" else "NULL"
            "SELECT ${SqlText.literal(t)} AS t, $rows AS n, $changes AS c, $synced AS s"
        }
        return warehouse.read(parts.joinToString(" UNION ALL ") + " ORDER BY t").maps().map {
            TableFigures(it["t"]!!, it["n"]?.toLong(), it["c"]?.toLong(), it["s"]?.toDouble())
        }
    }

    companion object {
        /** Tables of `raw` and `hist`, with their columns, from the warehouse's catalog. */
        internal fun existingTables(reader: WarehouseReader): Map<Pair<String, String>, Set<String>> {
            val t: ResultTable = reader.read(
                "SELECT table_schema, table_name, column_name FROM information_schema.columns " +
                    "WHERE table_schema IN ('raw', 'hist') ORDER BY table_schema, table_name, ordinal_position",
            )
            return t.rows.groupBy({ (it[0]!! to it[1]!!) }, { it[2]!! }).mapValues { it.value.toSet() }
        }
    }
}
