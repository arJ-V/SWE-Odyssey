package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.Cell
import com.fernbrook.cdc.core.ChangeOp
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.SourceChange
import com.fernbrook.cdc.core.SourceTransaction
import com.fernbrook.cdc.core.TupleData
import com.fernbrook.cdc.core.TupleDecoder
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TablesLoader
import com.fernbrook.cdc.testkit.FixtureColumn
import com.fernbrook.cdc.testkit.FixtureTable
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.ShopRows
import com.fernbrook.cdc.testkit.ShopSchema
import com.fernbrook.cdc.testkit.StreamSimulator
import com.fernbrook.cdc.testkit.TestMasks
import com.fernbrook.cdc.testkit.TestRepo
import com.fernbrook.cdc.testkit.WarehouseDump
import com.fernbrook.cdc.warehouse.Meta
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.matchers.collections.shouldHaveSize
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

/**
 * The applier fed by a simulated stream of the shop's tables (testkit's [StreamSimulator] over the
 * fixture schema, with the tree's own `tables.yaml` and warehouse schema): what `raw` holds after
 * a stream, whatever its batches and sessions were or how often it was applied, and what the
 * masks leave in `raw` and `hist`.
 *
 * The reference for `raw` is the same rows read as a snapshot (op SNAPSHOT, written set-based):
 * ADR 0002 says a row read by a snapshot and the same row read from the stream give the same
 * warehouse values, so the two must print the same, column for column.
 */
class StreamApplyTest {
    private val policy: Policy = TablesLoader.load(TestRepo.root())
    private val shop = ShopSchema.load()
    private val rows = ShopRows(shop)
    private val masker = TestMasks.masker()

    /** The fixture tables the policy replicates. */
    private val tables: List<FixtureTable> = shop.tables.filter { policy.forSource(it.qualifiedName) != null }

    private val opened = ArrayList<Warehouse>()

    private fun warehouse(): Warehouse = ScratchWarehouse.create().also { opened += it }

    @BeforeEach
    fun pinClock() {
        System.setProperty("cdc.now", "2025-03-10T09:00:00Z")
    }

    @AfterEach
    fun cleanUp() {
        System.clearProperty("cdc.now")
        opened.forEach { it.close() }
    }

    /**
     * A morning of traffic: twelve rows of every table, inserted four at a time with two tables per
     * transaction, then edits (every second row once, every third row again). Returns the
     * simulator and each table's last version of every row.
     */
    private fun morning(sim: StreamSimulator = StreamSimulator(shop)): Pair<StreamSimulator, Map<FixtureTable, Map<Long, Map<String, String?>>>> {
        val last = tables.associateWith { LinkedHashMap<Long, Map<String, String?>>() }
        for ((a, b) in tables.chunked(2).map { it.first() to it.last() }) {
            for (start in 1L..12L step 4) {
                sim.transaction {
                    for (id in start until start + 4) {
                        for (t in setOf(a, b)) rows.row(t.name, id).also { insert(t.qualifiedName, it); last.getValue(t)[id] = it }
                    }
                }
            }
        }
        for (version in 1..2) {
            for (t in tables) {
                val ids = (1L..12L).filter { it % (version + 1) == 0L }
                sim.transaction {
                    for (id in ids) rows.version(t.name, id, version).also { update(t.qualifiedName, it); last.getValue(t)[id] = it }
                }
            }
        }
        return sim to last
    }

    private fun applyStream(wh: Warehouse, txs: List<SourceTransaction>, slot: String = "test_slot"): ApplyStats {
        val applier = Applier(wh, policy, masker, slot)
        try {
            return wh.transaction { applier.apply(txs) }
        } finally {
            applier.close()
        }
    }

    /** [last] written as snapshot rows at [lsn], through the bulk path bootstrap uses. */
    private fun applySnapshot(wh: Warehouse, last: Map<FixtureTable, Map<Long, Map<String, String?>>>, lsn: Lsn) {
        val applier = Applier(wh, policy, masker, "test_slot", bulk = true)
        try {
            wh.transaction {
                for ((t, byId) in last) {
                    val relation = t.relation(0)
                    val table = policy.forSource(t.qualifiedName)!!
                    for (row in byId.values) {
                        val tuple = TupleData(t.columns.map { c -> row[c.name]?.let { Cell.Text(it) } ?: Cell.Null })
                        applier.applyChange(table, SourceChange(relation, ChangeOp.SNAPSHOT, TupleDecoder.decode(relation, tuple), null, 0), lsn, null)
                    }
                }
                applier.flush()
            }
        } finally {
            applier.close()
        }
    }

    private fun tableName(t: FixtureTable) = policy.forSource(t.qualifiedName)!!.name

    /** Every replicated table's raw rows, data columns plus the position and op of the row's last change. */
    private fun state(wh: Warehouse): Map<String, List<List<String?>>> = tables.associate { t ->
        val name = tableName(t)
        val cols = wh.columns("raw", name).keys.filter { !it.startsWith("_") } + listOf("_cdc_lsn", "_cdc_op", "_cdc_commit_ts")
        name to WarehouseDump.raw(wh, name, cols)
    }

    private fun assertSame(a: Map<String, List<List<String?>>>, b: Map<String, List<List<String?>>>) {
        for (name in a.keys + b.keys) {
            val diff = WarehouseDump.difference(a[name].orEmpty(), b[name].orEmpty())
            if (diff != null) throw AssertionError("raw.$name differs: $diff")
        }
    }

    @Test
    fun `a stream leaves raw as a snapshot of the same rows would`() {
        val (sim, last) = morning()
        val streamed = warehouse()
        val stats = applyStream(streamed, sim.decoded())
        stats.changes shouldBe sim.transactions.sumOf { it.changes }
        stats.skipped shouldBe 0

        val snapshot = warehouse()
        applySnapshot(snapshot, last, sim.position)
        for (t in tables) {
            val name = tableName(t)
            val a = WarehouseDump.raw(streamed, name)
            val diff = WarehouseDump.difference(a, WarehouseDump.raw(snapshot, name))
            if (diff != null) throw AssertionError("raw.$name: stream and snapshot differ: $diff")
            a shouldHaveSize 12
        }
    }

    @Test
    fun `every row carries the position, op and commit time of its last change`() {
        val (sim, _) = morning()
        val txs = sim.decoded()
        val wh = warehouse()
        applyStream(wh, txs)
        val invoices = tables.first { it.name == "invoices" }
        val lastChange = HashMap<Long, Pair<SourceTransaction, ChangeOp>>()
        for (tx in txs) for (c in tx.changes) {
            if (c.table == invoices.qualifiedName) lastChange[c.newValues!!["id"] as Long] = tx to c.op
        }
        val got = WarehouseDump.rows(wh, "SELECT id, _cdc_lsn, _cdc_op, CAST(epoch(_cdc_commit_ts) AS BIGINT) FROM raw.${tableName(invoices)} ORDER BY id")
        got.map { it[0]!!.toLong() } shouldBe (1L..12L).toList()
        for (row in got) {
            val (tx, op) = lastChange.getValue(row[0]!!.toLong())
            row[1] shouldBe tx.endLsn.value.toString()
            row[2] shouldBe op.code
            row[3] shouldBe tx.commitTime.epochSecond.toString()
        }
    }

    @Test
    fun `batches, and the stream applied again, do not change what raw holds`() {
        val (sim, _) = morning()
        val txs = sim.decoded()
        val whole = warehouse().also { applyStream(it, txs) }
        // one warehouse transaction per source transaction, then the whole stream again
        val pieces = warehouse()
        for (tx in txs) applyStream(pieces, listOf(tx))
        applyStream(pieces, txs)
        assertSame(state(whole), state(pieces))
        // and in reverse order: every older change loses to the newer one already there
        val reversed = warehouse().also { applyStream(it, txs.reversed()) }
        assertSame(state(whole), state(reversed))
    }

    @Test
    fun `a new session describes its tables again and resumes where the slot stood`() {
        val (sim, _) = morning()
        val all = sim.decoded()
        val half = all.size / 2
        val confirmed = all[half - 1].endLsn

        val resumed = sim.resume(confirmed)
        resumed.first().kind shouldBe 'B'
        // every table the resumed transactions touch is described before its first change
        val described = resumed.filter { it.kind == 'R' }.size
        described shouldBe all.drop(half).flatMap { tx -> tx.changes.map { it.table } }.toSet().size

        val wh = warehouse()
        applyStream(wh, all.take(half))
        applyStream(wh, sim.decoded(after = confirmed))
        assertSame(state(warehouse().also { applyStream(it, all) }), state(wh))
    }

    @Test
    fun `a restart mid-stream resends relations and changes nothing else`() {
        val sim = StreamSimulator(shop)
        val invoices = shop.table("invoices")
        sim.transaction { insert("invoices", rows.row("invoices", 1)) }
        sim.restart()
        sim.transaction { update("invoices", rows.version("invoices", 1, 1)) }
        sim.transaction { update("invoices", rows.version("invoices", 1, 2)) }
        sim.stream().map { it.kind }.joinToString("") shouldBe "BRICBRUCBUC"
        val wh = warehouse()
        applyStream(wh, sim.decoded())
        WarehouseDump.rows(wh, "SELECT status, _cdc_lsn FROM raw.${tableName(invoices)}") shouldBe
            listOf(listOf(rows.version("invoices", 1, 2)["status"], sim.transactions.last().endLsn.value.toString()))
    }

    @Test
    fun `changes of a table without an entry are counted per slot, not written`() {
        val widgets = FixtureTable("app", "widgets", listOf(
            FixtureColumn("id", "bigint", 20, -1, true), FixtureColumn("label", "text", 25, -1, false),
        ), listOf("id"))
        val sim = StreamSimulator(shop).define(widgets)
        val first = sim.transaction {
            insert("app.widgets", mapOf("id" to "1", "label" to "a"))
            insert("invoices", rows.row("invoices", 1))
        }
        val second = sim.transaction {
            update("app.widgets", mapOf("id" to "1", "label" to "b"))
            insert("app.widgets", mapOf("id" to "2", "label" to "c"))
        }
        val wh = warehouse()
        val stats = applyStream(wh, sim.decoded(), slot = "slot_a")
        stats.skipped shouldBe 3
        stats.changes shouldBe 1
        Meta(wh).skipped("slot_a") shouldBe listOf("app.widgets" to 3)
        Meta(wh).skipped("slot_b") shouldBe emptyList()
        WarehouseDump.rows(wh, "SELECT first_lsn, last_lsn FROM meta.skipped_relations WHERE slot = 'slot_a'") shouldBe
            listOf(listOf(first.endLsn.value.toString(), second.endLsn.value.toString()))
        wh.tableExists("raw", "widgets") shouldBe false
        WarehouseDump.count(wh, "raw.${tableName(shop.table("invoices"))}") shouldBe 1
    }

    @Test
    fun `masked columns hold the keyed hash of the value sent, or nothing`() {
        val tickets = shop.table("support_tickets")
        val table = policy.forSource(tickets.qualifiedName)!!
        val sim = StreamSimulator(shop)
        val row = rows.row("support_tickets", 4)
        sim.transaction { insert(tickets.qualifiedName, row) }
        val wh = warehouse()
        applyStream(wh, sim.decoded())

        val raw = wh.rows("SELECT * FROM raw.${table.name}").single()
        val hist = wh.rows("SELECT * FROM hist.${table.name}_changes").single()
        for (c in tickets.columns) {
            val expected = masker.apply(table.decide(c.name), row[c.name])?.toString()
            if (c.name !in raw) {
                // excluded: not a warehouse column at all
                table.warehouseColumns.contains(c.name) shouldBe false
                continue
            }
            if (c.name in table.entry.columns.hash) {
                expected!!.length shouldBe 64
                raw[c.name] shouldBe expected
                hist[c.name] shouldBe expected
            }
            if (c.name in table.entry.columns.redact) {
                raw[c.name] shouldBe null
                hist[c.name] shouldBe null
            }
        }
        // the same value under the same key and settings hashes the same: joins on hashes work
        masker.hash("email", row["requester_email"]) shouldBe raw["requester_email"]
    }

    @Test
    fun `history keeps every change with its transaction's position and its place in it`() {
        val sim = StreamSimulator(shop)
        val tx = sim.transaction {
            insert("refunds", rows.row("refunds", 1))
            insert("refunds", rows.row("refunds", 2))
            update("refunds", rows.version("refunds", 1, 1))
        }
        val wh = warehouse()
        applyStream(wh, sim.decoded())
        val name = tableName(shop.table("refunds"))
        WarehouseDump.rows(wh, "SELECT _cdc_lsn, _cdc_seq, _cdc_op, id FROM hist.${name}_changes ORDER BY _cdc_seq") shouldBe listOf(
            listOf(tx.endLsn.value.toString(), "0", "i", "1"),
            listOf(tx.endLsn.value.toString(), "1", "i", "2"),
            listOf(tx.endLsn.value.toString(), "2", "u", "1"),
        )
    }
}
