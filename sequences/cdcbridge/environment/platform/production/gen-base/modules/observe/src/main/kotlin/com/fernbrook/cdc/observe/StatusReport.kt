package com.fernbrook.cdc.observe

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.source.PrettyJson
import com.fernbrook.cdc.source.SlotState
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.warehouse.Checkpoint
import com.fernbrook.cdc.warehouse.Meta
import com.fernbrook.cdc.warehouse.Warehouse

/**
 * `cdcctl status --json`: the facts the text status prints, as one JSON document for scripts and
 * the on-call dashboard. It reads the same tables and views as [Status.render] and takes the schema
 * drift from [Status.drift] itself, so the two outputs cannot disagree about which columns differ:
 * a change to how drift is decided changes both.
 *
 * Where the text status fails outright (the source does not answer), the JSON names the part it
 * could not read under `errors` and still gives the warehouse's side.
 */
data class StatusReport(
    val slot: String,
    val production: String?,
    val sourceSystemIdentifier: String?,
    val slotState: SlotState?,
    val currentWal: Lsn?,
    val checkpoint: Checkpoint?,
    val tables: Map<String, Long?>,
    val skipped: List<Pair<String, Int>>,
    val drift: List<SchemaDrift>?,
    val errors: List<Part.Failed>,
) {
    /** The source belongs to another cluster than the one this warehouse was attached from. */
    val wrongWarehouse: Boolean
        get() = sourceSystemIdentifier != null && production != null && sourceSystemIdentifier != production

    /** The slot is behind what the warehouse confirmed: the source was restored (runbook on-call.md). */
    val sourceRestored: Boolean
        get() {
            val pos = slotState?.confirmedFlush ?: return false
            val cp = checkpoint ?: return false
            return pos < cp.confirmed
        }

    val lagBytes: Long?
        get() {
            val cur = currentWal ?: return null
            return slotState?.confirmedFlush?.let { cur.value - it.value }
        }

    /** The document, keys in a fixed order; callers may add keys (the CLI adds the bridge's last stop). */
    fun toMap(): LinkedHashMap<String, Any?> = linkedMapOf(
        "bridge" to "stopped",
        "production" to production,
        "source_system_identifier" to sourceSystemIdentifier,
        "wrong_warehouse" to wrongWarehouse,
        "slot" to slotMap(),
        "warehouse" to checkpoint?.let { linkedMapOf("committed" to it.committed.toString(), "confirmed" to it.confirmed.toString()) },
        "source_restored" to sourceRestored,
        "lag_bytes" to lagBytes,
        "tables" to LinkedHashMap(tables),
        "skipped_relations" to skipped.associateTo(LinkedHashMap()) { it.first to it.second },
        "schema_drift" to drift?.map { d ->
            linkedMapOf("table" to d.table, "source_only" to d.sourceOnly, "warehouse_only" to d.warehouseOnly)
        },
        "errors" to errors.map { linkedMapOf("part" to it.what, "error" to it.message) },
    )

    private fun slotMap(): Any? {
        if (errors.any { it.what == "source" }) return null
        val s = slotState ?: return linkedMapOf("name" to slot, "missing" to true)
        return linkedMapOf(
            "name" to s.name,
            "missing" to false,
            "confirmed" to s.confirmedFlush?.toString(),
            "restart" to s.restartLsn?.toString(),
            "active" to s.active,
            "wal_status" to s.walStatus.text.takeIf { it != "-" },
        )
    }

    fun json(extra: Map<String, Any?> = emptyMap()): String = PrettyJson.write(toMap().apply { putAll(extra) })

    companion object {
        /**
         * Reads the state with the bridge stopped (the warehouse open read-only), as `status` does.
         * [drift] defaults to [Status.drift] on the same source, warehouse and policy.
         */
        fun collect(
            source: SourceProbe,
            warehouse: Warehouse,
            policy: Policy,
            slot: String,
            drift: () -> List<SchemaDrift>,
        ): StatusReport {
            val errors = ArrayList<Part.Failed>()
            val view = when (val p = Part.of("source") { source.read() }) {
                is Part.Ok -> p.value
                is Part.Failed -> { errors += p; null }
            }
            val meta = Meta(warehouse)
            val tables = policy.tables.keys.sorted().associateWithTo(LinkedHashMap()) { t ->
                runCatching { (warehouse.scalar("SELECT count(*) FROM raw.$t") as Number).toLong() }.getOrNull()
            }
            val drifts = if (view == null) null else when (val p = Part.of("drift", drift)) {
                is Part.Ok -> p.value
                is Part.Failed -> { errors += p; null }
            }
            return StatusReport(
                slot = slot,
                production = meta.productionId(),
                sourceSystemIdentifier = view?.systemIdentifier,
                slotState = view?.slot(slot),
                currentWal = view?.currentWal,
                checkpoint = meta.checkpoint(slot),
                tables = tables,
                skipped = meta.skipped(slot),
                drift = drifts,
                errors = errors,
            )
        }

        /** The live source and [Status.drift]. */
        fun collect(source: Source, warehouse: Warehouse, policy: Policy, slot: String): StatusReport =
            collect(LiveSourceProbe(source), warehouse, policy, slot) { Status(source, warehouse, policy, slot).drift() }

        /** While the bridge runs, the text status prints one line; so does this. */
        fun running(pid: String, extra: Map<String, Any?> = emptyMap()): String =
            PrettyJson.write(linkedMapOf<String, Any?>("bridge" to "running", "pid" to pid.toLongOrNull()).apply { putAll(extra) })
    }
}
