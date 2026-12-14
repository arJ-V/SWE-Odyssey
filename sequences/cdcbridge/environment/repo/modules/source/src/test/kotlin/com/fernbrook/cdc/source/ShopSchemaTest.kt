package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.PgTypes
import com.fernbrook.cdc.testkit.FixtureSchemaException
import com.fernbrook.cdc.testkit.ShopSchema
import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test
import java.nio.file.Files

/**
 * testkit's fixture schema (`testkit/shop-schema.sql`) against the contract pages it is written
 * from (`docs/source/<table>.md`), and its parser. The page check skips where the tree has no
 * `docs/` (the image's warm build).
 */
class ShopSchemaTest {
    private val shop = ShopSchema.load()

    /** The first cell of each row of a page's column table: the column names. */
    private fun pageColumns(table: String): List<String>? {
        val page = TestRepo.root().resolve("docs/source/$table.md")
        if (!Files.isRegularFile(page)) return null
        return Files.readAllLines(page)
            .filter { it.startsWith("| `") }
            .map { it.removePrefix("| `").substringBefore('`') }
    }

    @Test
    fun `every fixture column is on its table's contract page, and so is the key`() {
        assumeTrue(Files.isDirectory(TestRepo.root().resolve("docs/source")), "no docs/ in this tree")
        for (t in shop.tables) {
            val page = pageColumns(t.name) ?: throw AssertionError("${t.qualifiedName}: no page docs/source/${t.name}.md")
            val extra = t.columnNames.filter { it !in page }
            if (extra.isNotEmpty()) throw AssertionError("${t.qualifiedName}: column(s) $extra are not on its contract page")
            val key = Files.readString(TestRepo.root().resolve("docs/source/${t.name}.md"))
                .lineSequence().first { it.startsWith("Key:") }
            key shouldBe "Key: ${t.key.joinToString(", ") { "`$it`" }}."
        }
    }

    @Test
    fun `the fixture parses into tables with type OIDs and modifiers`() {
        shop.schemas shouldBe setOf("app")
        shop.tables.map { it.name } shouldBe listOf(
            "invoices", "invoice_lines", "payments", "refunds", "support_tickets", "contracts", "contract_events",
            "addresses", "price_lists", "products",
        )
        val invoices = shop.table("app.invoices")
        invoices.key shouldBe listOf("id")
        invoices.column("id").typeOid shouldBe PgTypes.INT8
        invoices.column("id").notNull shouldBe true
        invoices.column("total_amount").type shouldBe "numeric(14,2)"
        invoices.column("total_amount").typmod shouldBe ((14 shl 16) or 2) + 4
        invoices.column("fx_rate").type shouldBe "numeric(12,4)"
        invoices.column("issued_at").typeOid shouldBe PgTypes.TIMESTAMPTZ
        invoices.column("issued_at").type shouldBe "timestamp with time zone"
        invoices.column("due_on").typeOid shouldBe PgTypes.DATE
        shop.table("products").column("discontinued").typeOid shouldBe PgTypes.BOOL
        shop.table("invoice_lines").column("qty").typeOid shouldBe PgTypes.INT4
    }

    @Test
    fun `a table's DDL parses back to the same table`() {
        for (t in shop.tables) {
            val again = ShopSchema.parse("CREATE SCHEMA app;\n" + t.ddl()).tables.single()
            again shouldBe t
        }
    }

    @Test
    fun `the parser refuses what it would misread`() {
        shouldThrow<FixtureSchemaException> { ShopSchema.parse("CREATE TABLE app.t (id bigint, v text);") }
            .message shouldContain "PRIMARY KEY"
        shouldThrow<FixtureSchemaException> { ShopSchema.parse("CREATE TABLE app.t (id bigint, v mood, PRIMARY KEY (id));") }
            .message shouldContain "unknown type 'mood'"
        shouldThrow<FixtureSchemaException> { ShopSchema.parse("CREATE TABLE app.t (id bigint, PRIMARY KEY (key));") }
            .message shouldContain "[key] are not columns"
        shouldThrow<FixtureSchemaException> { ShopSchema.parse("CREATE INDEX t_v ON app.t (v);") }
            .message shouldContain "not a fixture statement"
        shouldThrow<FixtureSchemaException> { ShopSchema.parse("CREATE TABLE app.t (id bigint, at timestamp(3), PRIMARY KEY (id));") }
            .message shouldContain "no modifier"
        ShopSchema.parse("CREATE TABLE app.t (id bigint NOT NULL, code varchar(8), PRIMARY KEY (id));").table("t")
            .column("code").type shouldBe "character varying(8)"
    }

    @Test
    fun `relations flag the identity's columns as the source does`() {
        val t = shop.table("addresses")
        t.relation(41).identityColumns shouldBe listOf("id")
        t.relation(41, 'f').identityColumns shouldBe t.columnNames
        t.relation(41, 'n').identityColumns shouldBe emptyList()
        shouldThrow<IllegalArgumentException> { t.relation(41, 'i') }
        shouldThrow<IllegalArgumentException> { t.withoutColumns("id") }
        t.withoutColumns("line2").columnNames.contains("line2") shouldBe false
    }
}
