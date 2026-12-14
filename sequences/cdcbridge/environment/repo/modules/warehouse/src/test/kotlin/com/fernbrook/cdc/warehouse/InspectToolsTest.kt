package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.testkit.ScratchWarehouse
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.collections.shouldNotContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/**
 * `wh tables`, `wh columns`, `wh size` and the meta browser over a scratch warehouse (the
 * baseline schema and this tree's migrations). The catalog is a fixture, not the tree's
 * catalog.yaml, so the checks hold whatever the catalog documents next.
 */
class InspectToolsTest {
    private val wh = ScratchWarehouse.create()
    private val reader = FileReader(wh)

    private val catalog = CatalogDocs.parse(
        """
        tables:
          meta.applied_batches:
            owner: data-platform
            description: bookkeeping of the bridge
            columns:
              batch_id: "batch number"
              after_lsn: "where the batch started"
          raw.invoices:
            owner: finance
            description: current state of invoices
            columns:
              id: "the source row's id"
              total_amount: "invoice total"
          raw.addresses:
            owner: support
            personal: [line1]
            columns:
              id: "id"
              line1: "street"
          raw.vanished:
            owner: finance
            columns: {}
        """.trimIndent(),
    )

    @AfterEach
    fun close() = wh.close()

    @Test
    fun `the inventory lists every schema's tables with their catalog owner`() {
        wh.execute("INSERT INTO raw.invoices (id, status) VALUES (1, 'open'), (2, 'paid'), (3, 'paid')")
        val inv = TableInventory(reader, catalog).list()
        val names = inv.tables.map { it.qualifiedName }
        names shouldContain "raw.invoices"
        names shouldContain "hist.invoices_changes"
        names shouldContain "meta.checkpoints"
        names shouldContain "dump.catalogue_daily"
        inv.tables.first { it.qualifiedName == "raw.invoices" }.let {
            it.owner shouldBe "finance"
            it.hasKey shouldBe true
            it.estimatedRows shouldBe 3
        }
        inv.tables.first { it.qualifiedName == "hist.invoices_changes" }.documented shouldBe false
        inv.notInWarehouse shouldContainExactly listOf("raw.vanished")
        val text = InventoryText.render(inv)
        text shouldContain "NOT IN CATALOG"
        text shouldContain "in the catalog, not in this warehouse: raw.vanished"
        text shouldContain "raw: "
    }

    @Test
    fun `exact counts, filters and the undocumented view`() {
        wh.execute("INSERT INTO raw.payments (id, status) VALUES (10, 'authorized')")
        val exact = TableInventory(reader, catalog).list(TableInventory.Filter(schemas = setOf("raw"), exact = true))
        exact.tables.all { it.schema == "raw" } shouldBe true
        exact.tables.first { it.name == "payments" }.exactRows shouldBe 1
        exact.tables.first { it.name == "refunds" }.exactRows shouldBe 0
        InventoryText.render(exact) shouldContain "rows "
        val like = TableInventory(reader, catalog).list(TableInventory.Filter(like = "%invoice%"))
        like.tables.map { it.qualifiedName }.toSet() shouldBe setOf("raw.invoices", "raw.invoice_lines", "hist.invoices_changes", "hist.invoice_lines_changes")
        val undocumented = TableInventory(reader, catalog).list(TableInventory.Filter(undocumentedOnly = true))
        undocumented.tables.none { it.documented } shouldBe true
        undocumented.notInWarehouse shouldBe emptyList()
    }

    @Test
    fun `views are listed and never counted`() {
        wh.executeScript("CREATE VIEW marts.open_invoices AS SELECT id FROM raw.invoices WHERE status = 'open'")
        val inv = TableInventory(reader, catalog).list(TableInventory.Filter(schemas = setOf("marts"), exact = true))
        inv.tables.single().let {
            it.kind shouldBe WarehouseTable.Kind.VIEW
            it.exactRows shouldBe null
            it.columns shouldBe 1
        }
    }

    @Test
    fun `columns carry key, meaning, personal tags and the policy's decision`() {
        val decisions = mapOf("addresses" to mapOf("line1" to "hash (text)", "city" to "allow"))
        val r = ColumnReport(reader, catalog) { t, c -> decisions[t]?.get(c) }.report("raw.addresses")
        r.kind shouldBe WarehouseTable.Kind.TABLE
        r.columns.first().let {
            it.name shouldBe "id"
            it.inKey shouldBe true
            it.type shouldBe "BIGINT"
        }
        r.columns.first { it.name == "line1" }.let {
            it.personal shouldBe true
            it.decision shouldBe "hash (text)"
            it.meaning shouldBe "street"
        }
        r.columns.first { it.name == "_cdc_lsn" }.let {
            it.bookkeeping shouldBe true
            it.decision shouldBe null
        }
        r.counterpart shouldBe "hist.addresses_changes"
        r.onlyHere shouldBe emptyList()
        r.undocumented shouldContain "city"
        r.undocumented shouldNotContain "line1"
        val text = ColumnReportText.render(r)
        text shouldContain "same columns as hist.addresses_changes"
        text shouldContain "key"
        text shouldContain "not in catalog"
    }

    @Test
    fun `columns line raw up with its history`() {
        wh.executeScript("ALTER TABLE raw.refunds ADD COLUMN channel VARCHAR")
        val raw = ColumnReport(reader, catalog).report("refunds")
        raw.onlyHere shouldContainExactly listOf("channel")
        val hist = ColumnReport(reader, catalog).report("hist.refunds_changes")
        hist.onlyInCounterpart shouldContainExactly listOf("channel")
        hist.columns.first { it.name == "_old_key" }.bookkeeping shouldBe true
        ColumnReportText.render(raw) shouldContain "not in hist.refunds_changes: channel"
        shouldThrow<IllegalArgumentException> { ColumnReport(reader, catalog).report("raw.nothing") }
    }

    @Test
    fun `size reads the catalog functions only`() {
        wh.execute("INSERT INTO raw.invoices (id, status) VALUES (1, 'open')")
        val r = StorageReport(reader, file = null).report(setOf("raw", "meta"))
        r.tables.map { it.qualifiedName } shouldContain "raw.invoices"
        r.tables.all { it.qualifiedName.startsWith("raw.") || it.qualifiedName.startsWith("meta.") } shouldBe true
        r.files.databaseBytes shouldBe null
        val text = StorageReportText.render(r, top = 3)
        text shouldContain "block size"
        text shouldContain "smaller table(s) not shown"
        text shouldContain "raw: "
    }

    @Test
    fun `the meta browser lists meta tables with counts and keys`() {
        batches(5)
        val tables = MetaBrowser(reader, catalog).tables()
        tables.map { it.name } shouldContain "applied_batches"
        tables.first { it.name == "applied_batches" }.let {
            it.rows shouldBe 5
            it.key shouldBe listOf("batch_id")
            it.description shouldBe "bookkeeping of the bridge"
        }
        tables.first { it.name == "skipped_relations" }.key shouldBe listOf("slot", "relation")
        MetaBrowserText.renderTables(tables, reader.via) shouldContain "meta.applied_batches"
    }

    @Test
    fun `pages follow the key and the next page starts after the last row`() {
        batches(5)
        val browser = MetaBrowser(reader, catalog)
        val one = browser.page(MetaBrowser.Request("applied_batches", limit = 2))
        one.rows.values("batch_id") shouldBe listOf("101", "102")
        one.matching shouldBe 5
        one.before shouldBe 0
        one.nextAfter shouldBe listOf("102")
        val two = browser.page(MetaBrowser.Request("meta.applied_batches", after = one.nextAfter, limit = 2))
        two.rows.values("batch_id") shouldBe listOf("103", "104")
        two.before shouldBe 2
        val three = browser.page(MetaBrowser.Request("applied_batches", after = two.nextAfter, limit = 2))
        three.rows.values("batch_id") shouldBe listOf("105")
        three.nextAfter shouldBe null
        val text = MetaBrowserText.renderPage(two, ResultText.Layout.GRID, rawLsn = false, via = reader.via)
        text shouldContain "rows 3-4 of 5 in meta.applied_batches, by batch_id"
        text shouldContain "next page: --after 104"
        text shouldContain "2/A0000300"
        text shouldNotContain "11274289920"
        MetaBrowserText.renderPage(two, ResultText.Layout.GRID, rawLsn = true, via = reader.via) shouldContain "11274289920"
    }

    @Test
    fun `filters, composite keys and tables without a key`() {
        wh.execute("INSERT INTO meta.skipped_relations VALUES ('s1', 'app.a', 1, 2, 3), ('s1', 'app.b', 1, 2, 3), ('s2', 'app.a', 1, 2, 3)")
        val browser = MetaBrowser(reader, catalog)
        val p = browser.page(MetaBrowser.Request("skipped_relations", where = listOf(MetaBrowser.parseFilter("slot=s1")), limit = 1))
        p.matching shouldBe 2
        p.nextAfter shouldBe listOf("s1", "app.a")
        val q = browser.page(MetaBrowser.Request("skipped_relations", where = listOf("slot" to "s1"), after = p.nextAfter, limit = 1))
        q.rows.values("relation") shouldBe listOf("app.b")
        q.before shouldBe 1
        shouldThrow<IllegalArgumentException> { browser.page(MetaBrowser.Request("skipped_relations", after = listOf("s1"))) }
        shouldThrow<IllegalArgumentException> { browser.page(MetaBrowser.Request("skipped_relations", where = listOf("nope" to "1"))) }

        wh.execute("INSERT INTO meta.production VALUES ('1001', 'one'), ('1002', 'two'), ('1003', 'three')")
        val o = browser.page(MetaBrowser.Request("production", limit = 2))
        o.nextAfter shouldBe null
        o.nextOffset shouldBe 2
        browser.page(MetaBrowser.Request("production", offset = 2, limit = 2)).rows.values("label") shouldBe listOf("three")
        shouldThrow<IllegalArgumentException> { browser.page(MetaBrowser.Request("production", after = listOf("x"))) }
        shouldThrow<IllegalArgumentException> { browser.page(MetaBrowser.Request("nothing")) }
    }

    /** Invented batches 101-105, positions 2/A0000000 onwards. */
    private fun batches(n: Int) {
        val base = 0x2A0000000L
        for (i in 1..n) {
            wh.execute(
                "INSERT INTO meta.applied_batches VALUES (?, 'test_slot', ?, ?, 2, 9, TIMESTAMPTZ '2025-02-03 04:05:06+00')",
                100L + i, base + (i - 1) * 0x100, base + i * 0x100,
            )
        }
    }
}
