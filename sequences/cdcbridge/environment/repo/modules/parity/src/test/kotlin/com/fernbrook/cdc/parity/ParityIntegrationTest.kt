package com.fernbrook.cdc.parity

import com.fernbrook.cdc.bootstrap.Resync
import com.fernbrook.cdc.policy.Decision
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TablesLoader
import com.fernbrook.cdc.testkit.ScratchDatabase
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.ShopRows
import com.fernbrook.cdc.testkit.ShopSchema
import com.fernbrook.cdc.testkit.TestMasks
import com.fernbrook.cdc.testkit.TestRepo
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

/**
 * Parity (runbook `parity-drift.md`) between a scratch source holding the fixture schema and a
 * warehouse loaded from it by resync: clean when they agree, and each kind of drift reported where
 * it is. Every test gets a fresh database and warehouse; skips without PGHOST or CREATEDB.
 */
class ParityIntegrationTest {
    private val shop = ShopSchema.load()
    private val rows = ShopRows(shop)
    private val policy: Policy = TablesLoader.load(TestRepo.root())
    private val masker = TestMasks.masker()
    private lateinit var db: ScratchDatabase
    private lateinit var wh: Warehouse

    private val names: List<String> = shop.tables.mapNotNull { policy.forSource(it.qualifiedName)?.name }

    private fun name(fixture: String) = policy.forSource(shop.table(fixture).qualifiedName)!!.name

    @BeforeEach
    fun up() {
        db = ScratchDatabase.openOrSkip()
        db.createShop(shop)
        for (t in shop.tables) db.insert(t, rows.rows(t.name, 1L..6L))
        wh = ScratchWarehouse.create()
        val resync = Resync(db.source, wh, policy, masker, "scratch_slot")
        for (n in names) resync.table(n)
    }

    @AfterEach
    fun down() {
        if (::wh.isInitialized) wh.close()
        if (::db.isInitialized) db.close()
    }

    private fun parity(name: String, with: com.fernbrook.cdc.policy.Masker = masker) = Parity(db.source, wh, policy, with).table(name)

    @Test
    fun `a warehouse loaded from the source is clean`() {
        for (n in names) {
            val p = parity(n)
            if (!p.clean) throw AssertionError(ParityReport.render(listOf(p)))
            p.sourceRows shouldBe 6
            p.warehouseRows shouldBe 6
        }
        ParityReport.render(names.map { parity(it) }).lines().filter { it.isNotEmpty() }.all { it.endsWith(": OK") } shouldBe true
    }

    @Test
    fun `rows and values that moved since are reported where they are`() {
        val invoices = shop.table("invoices")
        val status = listOf("void", "paid").first { it != rows.row("invoices", 2)["status"] }
        val edited = rows.version("invoices", 2, 1) + ("status" to status)
        db.update(invoices, edited)
        db.insert(invoices, listOf(rows.row("invoices", 7)))
        db.sql("DELETE FROM app.invoices WHERE id = 5")

        val p = parity(name("invoices"))
        p.clean shouldBe false
        p.missingInWarehouse shouldBe listOf("7")
        p.notAtSource shouldBe listOf("5")
        p.mismatches.filter { it.column == "status" }.single().let {
            it.key shouldBe "2"
            it.source shouldBe status
        }
        p.mismatches.map { it.key }.toSet() shouldBe setOf("2")
        val text = ParityReport.render(listOf(p))
        text shouldContain "${name("invoices")}: source 6 row(s), warehouse 6 row(s): DRIFT"
        text shouldContain "1 row(s) at the source not in the warehouse: 7"
        text shouldContain "1 row(s) in the warehouse not at the source: 5"
        text shouldContain "${name("invoices")}[2].status: source $status"
    }

    @Test
    fun `redacted columns are not compared`() {
        val invoices = shop.table("invoices")
        val table = policy.table(name("invoices"))
        table.decide("notes") shouldBe Decision.Redact
        db.update(invoices, rows.row("invoices", 3) + ("notes" to "changed by staff"))
        parity(table.name).clean shouldBe true
    }

    @Test
    fun `hashed columns compare by hash, so a key the warehouse was not written with shows as drift`() {
        val tickets = name("support_tickets")
        parity(tickets).clean shouldBe true
        val other = TestMasks.masker(keys = mapOf(1 to "a-key-the-warehouse-never-saw".toByteArray()))
        val p = parity(tickets, with = other)
        // every ticket has both contacts, so every hashed column differs, and nothing else does
        p.mismatches.map { it.column }.toSet() shouldBe policy.table(tickets).entry.columns.hash.keys
        p.mismatches.size shouldBe 6 * policy.table(tickets).entry.columns.hash.size
        p.missingInWarehouse shouldBe emptyList()
    }
}
