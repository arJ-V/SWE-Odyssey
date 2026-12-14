package com.fernbrook.cdc.bootstrap

import com.fernbrook.cdc.apply.Applier
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.SourceTransaction
import com.fernbrook.cdc.core.TransactionAssembler
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TablesLoader
import com.fernbrook.cdc.testkit.FixtureTable
import com.fernbrook.cdc.testkit.ScratchDatabase
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.ShopRows
import com.fernbrook.cdc.testkit.ShopSchema
import com.fernbrook.cdc.testkit.TestMasks
import com.fernbrook.cdc.testkit.TestRepo
import com.fernbrook.cdc.testkit.WarehouseDump
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterAll
import org.junit.jupiter.api.BeforeAll
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestInstance

/**
 * ADR 0002 on a real source: the fixture schema in a scratch database, rows written and edited
 * there, and the warehouse fed two ways, from the stream (a temporary slot, peeked, decoded and
 * applied as the bridge applies) and by resync (a snapshot through the bulk path). Both must
 * leave `raw` printing the same values, and the stream applied over the later snapshot must
 * change nothing in `raw` (every change is older than the snapshot).
 *
 * Uses the tree's `tables.yaml` and warehouse schema; skips without PGHOST or CREATEDB.
 */
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class StreamSnapshotIntegrationTest {
    private val shop = ShopSchema.load()
    private val rows = ShopRows(shop)
    private val policy: Policy = TablesLoader.load(TestRepo.root())
    private val masker = TestMasks.masker()
    private val publication = "cdc_scratch_pub"
    private lateinit var db: ScratchDatabase
    private lateinit var stream: List<SourceTransaction>
    private val opened = ArrayList<Warehouse>()

    /** The fixture tables the policy replicates, with their policy names. */
    private val tables: List<Pair<FixtureTable, String>> =
        shop.tables.mapNotNull { t -> policy.forSource(t.qualifiedName)?.let { t to it.name } }

    @BeforeAll
    fun up() {
        db = ScratchDatabase.openOrSkip()
        db.createShop(shop)
        db.publication(publication, tables.map { it.first.qualifiedName })
        val slot = db.name + "_slot"
        db.temporarySlot(slot)
        for ((t, _) in tables) {
            db.insert(t, rows.rows(t.name, 1L..8L))
            db.insert(t, rows.rows(t.name, 9L..15L))
            for (id in 2L..15L step 3) db.update(t, rows.version(t.name, id, 1))
            for (id in 4L..15L step 5) db.update(t, rows.version(t.name, id, 2))
        }
        val asm = TransactionAssembler()
        stream = db.peek(slot, publication).mapNotNull { asm.accept(PgOutputDecoder.decode(it.bytes)) }
    }

    @AfterAll
    fun down() {
        opened.forEach { it.close() }
        if (::db.isInitialized) db.close()
    }

    private fun warehouse(): Warehouse = ScratchWarehouse.create().also { opened += it }

    private fun applyStream(wh: Warehouse) {
        val applier = Applier(wh, policy, masker, "scratch_slot")
        try {
            wh.transaction { applier.apply(stream) }
        } finally {
            applier.close()
        }
    }

    private fun resync(wh: Warehouse, chunkRows: Int? = null) {
        val resync = Resync(db.source, wh, policy, masker, "scratch_slot")
        for ((_, name) in tables) resync.table(name, chunkRows = chunkRows)
    }

    private fun state(wh: Warehouse, withBookkeeping: Boolean = false): Map<String, List<List<String?>>> = tables.associate { (_, name) ->
        val cols = wh.columns("raw", name).keys.filter { !it.startsWith("_") } + if (withBookkeeping) listOf("_cdc_lsn", "_cdc_op") else emptyList()
        name to WarehouseDump.raw(wh, name, cols)
    }

    private fun assertSame(what: String, a: Map<String, List<List<String?>>>, b: Map<String, List<List<String?>>>) {
        for (name in a.keys) {
            val diff = WarehouseDump.difference(a.getValue(name), b.getValue(name))
            if (diff != null) throw AssertionError("$what, raw.$name: $diff")
        }
    }

    @Test
    fun `the stream and a snapshot of the same rows leave the same raw`() {
        val streamed = warehouse().also { applyStream(it) }
        val snapshot = warehouse().also { resync(it) }
        assertSame("stream against snapshot", state(streamed), state(snapshot))
        for ((_, name) in tables) WarehouseDump.count(streamed, "raw.$name") shouldBe 15
    }

    @Test
    fun `the stream applied over a later snapshot changes nothing in raw`() {
        val wh = warehouse().also { resync(it) }
        val before = state(wh, withBookkeeping = true)
        applyStream(wh)
        assertSame("after the stream", before, state(wh, withBookkeeping = true))
        val latest = stream.last().endLsn.value
        for ((_, name) in tables) {
            val positions = WarehouseDump.rows(wh, "SELECT DISTINCT _cdc_lsn, _cdc_op FROM raw.$name")
            positions.size shouldBe 1
            (positions.single()[0]!!.toLong() >= latest) shouldBe true
            positions.single()[1] shouldBe "r"
        }
    }

    @Test
    fun `a chunked resync writes what a whole one writes`() {
        val whole = warehouse().also { resync(it) }
        val chunked = warehouse().also { resync(it, chunkRows = 10) }
        assertSame("whole against chunked", state(whole), state(chunked))
    }

    @Test
    fun `stream rows carry their transaction's position, older than the snapshot's`() {
        val wh = warehouse().also { applyStream(it) }
        val ends = stream.map { it.endLsn.value }.toSet()
        for ((_, name) in tables) {
            val positions = WarehouseDump.rows(wh, "SELECT DISTINCT _cdc_lsn FROM raw.$name").map { it[0]!!.toLong() }
            (positions.toSet() - ends) shouldBe emptySet()
        }
        val snapshotAt = db.currentWalLsn().value
        (stream.last().endLsn.value <= snapshotAt) shouldBe true
    }

    @Test
    fun `bootstrap loads an empty table and refuses one with rows`() {
        val wh = warehouse()
        val resync = Resync(db.source, wh, policy, masker, "scratch_slot")
        val name = tables.first { it.first.name == "refunds" }.second
        resync.bootstrap(name) shouldBe 15
        WarehouseDump.count(wh, "raw.$name") shouldBe 15
        shouldThrow<IllegalArgumentException> { resync.bootstrap(name) }.message shouldContain "use resync"
        resync.table(name, where = "id <= 3") shouldBe 3
    }
}
