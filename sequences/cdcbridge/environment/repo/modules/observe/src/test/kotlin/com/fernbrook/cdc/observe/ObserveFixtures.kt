package com.fernbrook.cdc.observe

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.policy.ColumnDecisions
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TableEntry
import com.fernbrook.cdc.policy.TablesFile
import com.fernbrook.cdc.source.SlotState
import com.fernbrook.cdc.source.WalStatus
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.warehouse.Warehouse
import java.time.Instant

/**
 * A small invented world for the observability tests: a `store` source with tables `widgets`
 * and `labels` (and `parts`, which has an entry but no warehouse table yet), the bridge's slot
 * `bridge_test`, and other slots of other consumers.
 */
object ObserveFixtures {
    const val SLOT = "bridge_test"
    const val PUBLICATION = "pub_test"

    fun policy(): Policy = Policy(
        TablesFile(
            version = 3, publication = PUBLICATION,
            tables = mapOf(
                "widgets" to TableEntry(source = "app.widgets", key = listOf("id"), columns = ColumnDecisions(allow = listOf("id", "name"))),
                "labels" to TableEntry(source = "app.labels", key = listOf("id"), columns = ColumnDecisions(allow = listOf("id", "text"))),
                "parts" to TableEntry(source = "app.parts", key = listOf("id"), columns = ColumnDecisions(allow = listOf("id"))),
            ),
        ),
    )

    /** The tree's baseline schema plus raw and hist tables for `widgets`, and raw only for `labels`. */
    fun warehouse(): Warehouse = ScratchWarehouse.create().also { wh ->
        wh.executeScript(
            """
            CREATE TABLE raw.widgets (id BIGINT PRIMARY KEY, name VARCHAR, _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ);
            CREATE TABLE hist.widgets_changes (id BIGINT, name VARCHAR, _cdc_lsn BIGINT, _cdc_seq INTEGER, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _old_key VARCHAR);
            CREATE TABLE raw.labels (id BIGINT PRIMARY KEY, text VARCHAR, _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ);
            """.trimIndent(),
        )
    }

    fun widget(wh: Warehouse, id: Long, lsn: Long, syncedAt: String) {
        wh.execute(
            "INSERT INTO raw.widgets VALUES (?, ?, ?, 'I', CAST(? AS TIMESTAMPTZ), CAST(? AS TIMESTAMPTZ))",
            id, "widget $id", lsn, syncedAt, syncedAt,
        )
        wh.execute("INSERT INTO hist.widgets_changes VALUES (?, ?, ?, 0, 'I', CAST(? AS TIMESTAMPTZ), NULL)", id, "widget $id", lsn, syncedAt)
    }

    fun batch(wh: Warehouse, id: Long, after: Long, through: Long, txns: Int, changes: Int, appliedAt: String?, slot: String = SLOT) {
        wh.execute(
            "INSERT INTO meta.applied_batches VALUES (?, ?, ?, ?, ?, ?, CAST(? AS TIMESTAMPTZ))",
            id, slot, after, through, txns, changes, appliedAt,
        )
    }

    fun checkpoint(wh: Warehouse, committed: Long, confirmed: Long, slot: String = SLOT) {
        wh.execute(
            "INSERT INTO meta.checkpoints VALUES (?, ?, ?, CAST('2025-03-04 10:00:00+00' AS TIMESTAMPTZ))",
            slot, committed, confirmed,
        )
    }

    fun production(wh: Warehouse, id: String) {
        wh.execute("INSERT INTO meta.production VALUES (?, 'test')", id)
    }

    fun slot(
        name: String,
        confirmed: Long? = 0x3000000L,
        restart: Long? = confirmed?.minus(0x10000),
        active: Boolean = false,
        status: WalStatus = WalStatus.RESERVED,
        safe: Long? = null,
    ) = SlotState(
        name = name, plugin = "pgoutput", slotType = "logical", database = "store", temporary = false,
        active = active, activePid = if (active) 4242 else null, xminAge = null, catalogXminAge = 12,
        restartLsn = restart?.let(::Lsn), confirmedFlush = confirmed?.let(::Lsn), walStatus = status,
        safeWalSize = safe, twoPhase = false, conflicting = false,
    )

    fun view(current: Long = 0x3400000L, sysid: String = "7100000000000000001", slots: List<SlotState> = emptyList()) =
        SourceView(Lsn(current), sysid, 160004, slots)

    fun probe(view: SourceView) = SourceProbe { view }

    val unreachable = SourceProbe { throw java.sql.SQLException("Connection to 127.0.0.1:1 refused.\n  Detail: nothing listens") }

    fun epoch(text: String): Double = Instant.parse(text).epochSecond.toDouble()
}
