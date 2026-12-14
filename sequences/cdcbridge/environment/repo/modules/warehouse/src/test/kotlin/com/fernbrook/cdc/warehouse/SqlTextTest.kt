package com.fernbrook.cdc.warehouse

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class SqlTextTest {
    @Test
    fun `identifiers are quoted only when they must be`() {
        SqlText.ident("invoices") shouldBe "invoices"
        SqlText.ident("_cdc_lsn") shouldBe "_cdc_lsn"
        SqlText.ident("Order") shouldBe "\"Order\""
        SqlText.ident("order") shouldBe "\"order\""
        SqlText.ident("a\"b") shouldBe "\"a\"\"b\""
        SqlText.qualified("raw", "select") shouldBe "raw.\"select\""
    }

    @Test
    fun `literals double their quotes`() {
        SqlText.literal("o'neil") shouldBe "'o''neil'"
        SqlText.literal("") shouldBe "''"
    }

    @Test
    fun `qualified names take plain parts only`() {
        SqlText.parseQualified("hist.payments_changes") shouldBe ("hist" to "payments_changes")
        SqlText.parseQualified("invoices", defaultSchema = "raw") shouldBe ("raw" to "invoices")
        shouldThrow<IllegalArgumentException> { SqlText.parseQualified("invoices") }
        shouldThrow<IllegalArgumentException> { SqlText.parseQualified("raw.invoices; DROP TABLE x") }
        shouldThrow<IllegalArgumentException> { SqlText.parseQualified("a.b.c") }
    }

    @Test
    fun `one line drops line comments and keeps quoted text`() {
        val sql = """
            SELECT id, -- the key
                   'a  -- not a comment' AS s
            FROM raw.invoices   /* keep */
            WHERE id > 3;
        """.trimIndent()
        SqlText.oneLine(sql) shouldBe "SELECT id, 'a  -- not a comment' AS s FROM raw.invoices /* keep */ WHERE id > 3"
    }

    @Test
    fun `one line refuses a quoted newline`() {
        shouldThrow<IllegalArgumentException> { SqlText.oneLine("SELECT 'a\nb'") }
        shouldThrow<IllegalArgumentException> { SqlText.oneLine("SELECT 'open") }
        shouldThrow<IllegalArgumentException> { SqlText.oneLine("SELECT 1 /* open") }
    }

    @Test
    fun `statements are classified by their first word`() {
        SqlText.kind("  -- note\n (SELECT 1)") shouldBe StatementKind.READ
        SqlText.kind("/* x */ WITH a AS (SELECT 1) SELECT * FROM a") shouldBe StatementKind.READ
        SqlText.kind("explain select 1") shouldBe StatementKind.READ
        SqlText.kind("EXPLAIN ANALYZE SELECT 1") shouldBe StatementKind.READ
        SqlText.kind("EXPLAIN ANALYZE DELETE FROM raw.invoices") shouldBe StatementKind.WRITE
        SqlText.kind("pragma database_size") shouldBe StatementKind.READ
        SqlText.kind("PRAGMA threads=4") shouldBe StatementKind.SETTING
        SqlText.kind("update raw.invoices set status = 'x'") shouldBe StatementKind.WRITE
        SqlText.kind("ALTER TABLE raw.invoices ADD COLUMN x INT") shouldBe StatementKind.SCHEMA
        SqlText.kind("CHECKPOINT") shouldBe StatementKind.CONTROL
        SqlText.kind("ATTACH 'x.duckdb'") shouldBe StatementKind.SETTING
        SqlText.kind("   ") shouldBe StatementKind.EMPTY
        SqlText.kind("GRANT x") shouldBe StatementKind.OTHER
    }
}
