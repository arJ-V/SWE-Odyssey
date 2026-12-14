package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.WarehouseDump
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import java.nio.file.Files
import java.nio.file.Path
import java.util.Comparator

/**
 * The two warehouse ledgers deploy runs (ADR 0008): migrations and ops steps, applied once, in
 * order, recorded, and refused when a number is reused or comes too late. Steps live in a
 * temporary directory; numbers start at 0101, above any the tree's own ledgers use.
 */
class LedgersTest {
    private val dir: Path = Files.createTempDirectory("cdc-ledgers-")
    private val wh = ScratchWarehouse.create()

    @AfterEach
    fun cleanUp() {
        wh.close()
        Files.walk(dir).use { s -> s.sorted(Comparator.reverseOrder()).forEach { Files.deleteIfExists(it) } }
    }

    private fun file(sub: String, name: String, text: String): Path =
        Files.createDirectories(dir.resolve(sub)).resolve(name).also { Files.writeString(it, text) }

    private fun applied(table: String) =
        WarehouseDump.rows(wh, "SELECT number, name FROM meta.$table WHERE number > 100 ORDER BY number").map { it[0] + " " + it[1] }

    @Test
    fun `migrations run once, in number order, each in its own transaction`() {
        file("m", "0102_add_label.sql", "ALTER TABLE scratch.widgets ADD COLUMN label VARCHAR;")
        file("m", "0101_widgets.sql", "CREATE SCHEMA scratch;\n-- one table; the semicolon in 'a;b' is not a statement end\nCREATE TABLE scratch.widgets (id BIGINT, note VARCHAR DEFAULT 'a;b');")
        file("m", "README.md", "not a migration")
        val log = ArrayList<String>()
        val migrations = Migrations(wh, dir.resolve("m"))
        migrations.applyPending { log += it } shouldBe 2
        log shouldBe listOf("warehouse: applied migration 0101_widgets.sql", "warehouse: applied migration 0102_add_label.sql")
        wh.columns("scratch", "widgets").keys.toList() shouldBe listOf("id", "note", "label")
        applied("schema_migrations") shouldBe listOf("101 widgets", "102 add_label")
        migrations.applyPending { log += it } shouldBe 0
    }

    @Test
    fun `a failing migration leaves nothing behind and is not recorded`() {
        file("m", "0101_two_statements.sql", "CREATE TABLE main.half_done (id BIGINT);\nSELECT * FROM no_such_table;")
        shouldThrow<Exception> { Migrations(wh, dir.resolve("m")).applyPending { } }
        wh.tableExists("main", "half_done") shouldBe false
        applied("schema_migrations") shouldBe emptyList()
    }

    @Test
    fun `a number at or below the highest applied, or applied under another name, is refused`() {
        file("m", "0101_a.sql", "CREATE TABLE main.a (id BIGINT);")
        file("m", "0103_c.sql", "CREATE TABLE main.c (id BIGINT);")
        Migrations(wh, dir.resolve("m")).applyPending { }
        file("m", "0102_b.sql", "CREATE TABLE main.b (id BIGINT);")
        shouldThrow<LedgerException> { Migrations(wh, dir.resolve("m")).pending() }.message shouldContain
            "0102_b.sql: number 102 is at or below the highest applied (103); use 104 or above"
        Files.delete(dir.resolve("m/0102_b.sql"))
        Files.move(dir.resolve("m/0103_c.sql"), dir.resolve("m/0103_see.sql"))
        shouldThrow<LedgerException> { Migrations(wh, dir.resolve("m")).pending() }.message shouldContain
            "number 103 was applied as 'c'"
    }

    @Test
    fun `ops steps run through their kind's handler and are recorded with it`() {
        file("o", "0101_first.yaml", "kind: note\ntext: hello\n")
        file("o", "0102_second.yaml", "kind: note\ntext: again\n")
        val registry = OpRegistry()
        val seen = ArrayList<String>()
        registry.register("note", "records its text") { step, log -> seen += "${step.number}:${step.params.string("text")}"; log("noted") }
        val log = ArrayList<String>()
        WarehouseOps(wh, dir.resolve("o"), registry).applyPending { log += it } shouldBe 2
        seen shouldBe listOf("101:hello", "102:again")
        log shouldBe listOf("noted", "warehouse_ops: applied 0101_first.yaml (note)", "noted", "warehouse_ops: applied 0102_second.yaml (note)")
        WarehouseDump.rows(wh, "SELECT number, kind FROM meta.ops_applied WHERE number > 100 ORDER BY 1") shouldBe
            listOf(listOf("101", "note"), listOf("102", "note"))
        WarehouseOps(wh, dir.resolve("o"), registry).pending() shouldBe emptyList()
    }

    @Test
    fun `a step of an unknown kind stops deploy before any step runs`() {
        file("o", "0101_fine.yaml", "kind: note\n")
        file("o", "0102_mystery.yaml", "kind: rewrite_everything\n")
        val registry = OpRegistry()
        var ran = 0
        registry.register("note", "counts") { _, _ -> ran++ }
        shouldThrow<LedgerException> { WarehouseOps(wh, dir.resolve("o"), registry).applyPending { } }.message shouldContain
            "unknown op kind 'rewrite_everything' (known: [note])"
        ran shouldBe 0
        applied("ops_applied") shouldBe emptyList()
    }

    @Test
    fun `a step without a kind is not a step`() {
        file("o", "0101_kindless.yaml", "tables: [invoices]\n")
        shouldThrow<Exception> { WarehouseOps.steps(dir.resolve("o")) }.message shouldContain "'kind' is required"
        WarehouseOps.steps(dir.resolve("absent")) shouldBe emptyList()
        Migrations.files(dir.resolve("absent")) shouldBe emptyList()
    }

    @Test
    fun `scripts split on semicolons outside quotes and comments`() {
        SqlScript.split("SELECT 1; SELECT ';' -- a; comment\n; SELECT \"a;b\" FROM t;\n\n") shouldBe
            listOf("SELECT 1", "SELECT ';'", "SELECT \"a;b\" FROM t")
        SqlScript.split("-- only a comment\n") shouldBe emptyList()
        SqlScript.split("SELECT 'it''s';") shouldBe listOf("SELECT 'it''s'")
    }

    @Test
    fun `the registry lists its kinds with their help, sorted`() {
        val r = OpRegistry()
        r.register("resync", "re-read rows") { _, _ -> }
        r.register("backfill", "fill a column") { _, _ -> }
        r.kinds() shouldBe sortedMapOf("backfill" to "fill a column", "resync" to "re-read rows")
        r.kinds().keys.toList() shouldBe listOf("backfill", "resync")
    }
}
