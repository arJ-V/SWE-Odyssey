package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.ChangeOp
import com.fernbrook.cdc.core.HouseClock
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.PgTypes
import com.fernbrook.cdc.core.RelationColumn
import com.fernbrook.cdc.core.RelationMessage
import com.fernbrook.cdc.core.SourceChange
import com.fernbrook.cdc.policy.MaskSettings
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.TablesLoader
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.TestRepo
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test
import java.math.BigDecimal

class BulkLoaderTest {
    private val relation = RelationMessage(0, "app", "contracts", 'd', listOf(
        RelationColumn(true, "id", PgTypes.INT8, -1), RelationColumn(false, "customer_id", PgTypes.INT8, -1),
        RelationColumn(false, "title", PgTypes.TEXT, -1), RelationColumn(false, "status", PgTypes.TEXT, -1),
        RelationColumn(false, "terms", PgTypes.TEXT, -1), RelationColumn(false, "value", PgTypes.NUMERIC, ((14 shl 16) or 2) + 4),
    ))

    private fun rows(n: Int) = (1..n).map { i ->
        SourceChange(relation, ChangeOp.SNAPSHOT, mapOf(
            "id" to i.toLong(), "customer_id" to 7L, "title" to "t, \"$i\"", "status" to if (i % 2 == 0) "active" else "draft",
            "terms" to "line one\nline \"two\", $i", "value" to BigDecimal("1049.87"),
        ), null, 0)
    }

    private fun load(wh: Warehouse, bulk: Boolean) {
        val policy = TablesLoader.load(TestRepo.root())
        val applier = Applier(wh, policy, Masker(emptyMap(), MaskSettings.DEFAULT), "t", bulk = bulk)
        wh.transaction {
            // a newer row already there: the snapshot must not overwrite it
            applier.applyChange(policy.table("contracts"), rows(1).single().copy(op = ChangeOp.INSERT), Lsn(500), null)
            for (c in rows(50)) applier.applyChange(policy.table("contracts"), c, Lsn(300), null)
            applier.flush()
        }
        applier.close()
    }

    private fun dump(wh: Warehouse, sql: String) = wh.query(sql) { rs -> (1..rs.metaData.columnCount).map { rs.getString(it) } }

    @Test
    fun `bulk and row-by-row give the same warehouse`() {
        System.setProperty("cdc.now", "2026-01-01T00:00:00Z")
        try {
            ScratchWarehouse.create().use { a ->
                ScratchWarehouse.create().use { b ->
                    load(a, bulk = false)
                    load(b, bulk = true)
                    val raw = "SELECT id, customer_id, title, status, terms, value, _cdc_lsn, _cdc_op FROM raw.contracts ORDER BY id"
                    val hist = "SELECT _cdc_lsn, _cdc_seq, _cdc_op, id, title, terms, value FROM hist.contracts_changes ORDER BY _cdc_lsn, id"
                    dump(b, raw) shouldBe dump(a, raw)
                    dump(b, hist) shouldBe dump(a, hist)
                    dump(b, "SELECT _cdc_lsn FROM raw.contracts WHERE id = 1") shouldBe listOf(listOf("500"))
                }
            }
        } finally {
            System.clearProperty("cdc.now")
        }
        HouseClock.now()
    }
}
