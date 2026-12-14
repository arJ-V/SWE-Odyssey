package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.policy.Normalizers
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.ScratchWarehouseDir
import com.fernbrook.cdc.testkit.WarehouseDump
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import java.nio.file.Files

/**
 * `meta`, the bridge's bookkeeping, through [Meta]; and attaching a production warehouse
 * ([Restore]), which trusts `meta.production` to say which cluster a warehouse's positions belong
 * to. Positions and identifiers are made up.
 */
class MetaTest {
    @BeforeEach
    fun pinClock() {
        System.setProperty("cdc.now", "2025-06-02T08:00:00Z")
    }

    @AfterEach
    fun unpin() {
        System.clearProperty("cdc.now")
    }

    @Test
    fun `a checkpoint is one row per slot, replaced on every save`() {
        ScratchWarehouse.create().use { wh ->
            val meta = Meta(wh)
            meta.checkpoint("s1") shouldBe null
            meta.saveCheckpoint("s1", Lsn.parse("2/A0000100"), Lsn.parse("2/A0000100"))
            meta.saveCheckpoint("s1", Lsn.parse("2/A0000200"), Lsn.parse("2/A0000280"))
            meta.saveCheckpoint("s2", Lsn.parse("3/10"), Lsn.parse("3/10"))
            meta.checkpoint("s1") shouldBe Checkpoint("s1", Lsn.parse("2/A0000200"), Lsn.parse("2/A0000280"))
            meta.checkpoint("s2")!!.committed.toString() shouldBe "3/10"
            WarehouseDump.count(wh, "meta.checkpoints") shouldBe 2
            WarehouseDump.rows(wh, "SELECT updated_at = TIMESTAMPTZ '2025-06-02 08:00:00+00' FROM meta.checkpoints WHERE slot = 's1'") shouldBe
                listOf(listOf("true"))
        }
    }

    @Test
    fun `batches are numbered from one and keep their range as given`() {
        ScratchWarehouse.create().use { wh ->
            val meta = Meta(wh)
            meta.nextBatchId() shouldBe 1L
            meta.recordBatch(1, "s1", Lsn.parse("2/A0000000"), Lsn.parse("2/A0000400"), 3, 40)
            meta.recordBatch(meta.nextBatchId(), "s1", Lsn.parse("2/A0000400"), Lsn.parse("2/A0000900"), 1, 2)
            meta.nextBatchId() shouldBe 3L
            val b = meta.batch(2)!!
            b.after.toString() shouldBe "2/A0000400"
            b.through.toString() shouldBe "2/A0000900"
            b.txns shouldBe 1
            b.changes shouldBe 2
            meta.batch(9) shouldBe null
        }
    }

    @Test
    fun `positions above 2^63 survive the BIGINT column`() {
        ScratchWarehouse.create().use { wh ->
            val high = Lsn.parse("FFFFFFFF/FFFFFF00")
            Meta(wh).saveCheckpoint("far", high, high)
            Meta(wh).checkpoint("far")!!.committed shouldBe high
            (Meta(wh).checkpoint("far")!!.committed > Lsn.parse("1/0")) shouldBe true
        }
    }

    @Test
    fun `skipped changes add up per slot and relation`() {
        ScratchWarehouse.create().use { wh ->
            val meta = Meta(wh)
            meta.recordSkipped("s1", "app.widgets", Lsn(100), 2)
            meta.recordSkipped("s1", "app.widgets", Lsn(300), 5)
            meta.recordSkipped("s1", "app.labels", Lsn(200), 1)
            meta.recordSkipped("s2", "app.widgets", Lsn(400), 1)
            meta.skipped("s1") shouldBe listOf("app.labels" to 1, "app.widgets" to 7)
            meta.skipped("s2") shouldBe listOf("app.widgets" to 1)
            WarehouseDump.rows(wh, "SELECT first_lsn, last_lsn FROM meta.skipped_relations WHERE slot = 's1' AND relation = 'app.widgets'") shouldBe
                listOf(listOf("100", "300"))
        }
    }

    @Test
    fun `mask settings default until the warehouse records its own`() {
        ScratchWarehouse.create().use { wh ->
            val meta = Meta(wh)
            meta.maskSettings().keyVersion shouldBe 1
            meta.maskSettings().normalizers shouldBe Normalizers.DEFAULTS
            wh.execute("INSERT INTO meta.mask_keys VALUES (1, 'retired', DATE '2024-01-01', DATE '2025-01-01'), (2, 'current', DATE '2025-01-01', NULL)")
            wh.execute("INSERT INTO meta.mask_settings VALUES ('email', 'email-v2', DATE '2025-01-01')")
            val s = meta.maskSettings()
            s.keyVersion shouldBe 2
            s.normalizerFor("email") shouldBe "email-v2"
            s.normalizerFor("phone") shouldBe Normalizers.DEFAULTS.getValue("phone")
        }
    }

    @Test
    fun `a production warehouse attaches only to the cluster it belongs to`() {
        ScratchWarehouseDir.create().use { production ->
            production.open().use { it.execute("INSERT INTO meta.production VALUES ('7100000000000000042', 'scratch')") }
            ScratchWarehouseDir.create().use { work ->
                Files.delete(work.path)
                val log = ArrayList<String>()
                shouldThrow<LedgerException> {
                    Restore.attach(production.path, work.path, "7100000000000000099", replace = false) { log += it }
                }.message shouldContain "belongs to production 7100000000000000042, but the source is 7100000000000000099"
                Files.exists(work.path) shouldBe false

                Restore.attach(production.path, work.path, "7100000000000000042", replace = false) { log += it } shouldBe true
                log shouldBe listOf("warehouse: attached production 7100000000000000042 from ${production.path}")
                work.open(readOnly = true).use { Meta(it).productionId() shouldBe "7100000000000000042" }
                // an attached warehouse stays unless replacing is asked for
                Restore.attach(production.path, work.path, "7100000000000000042", replace = false) { log += it } shouldBe false
                Files.exists(work.path.resolveSibling("warehouse.duckdb.attaching")) shouldBe false
            }
        }
    }

    @Test
    fun `a read-only open refuses writes and a missing file`() {
        ScratchWarehouseDir.create().use { d ->
            d.open(readOnly = true).use { wh ->
                wh.readOnly shouldBe true
                shouldThrow<Exception> { wh.execute("INSERT INTO meta.production VALUES ('x', 'y')") }
            }
            shouldThrow<IllegalArgumentException> { Warehouse.open(d.dir.resolve("absent.duckdb"), readOnly = true) }
                .message shouldContain "no warehouse at"
        }
    }
}
