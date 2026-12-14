package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.testkit.ScratchWarehouse
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import java.nio.file.Files

class LedgerDiffTest {
    private val diff = LedgerDiff(mapOf(Ledger.WAREHOUSE_OPS to setOf("resync", "bootstrap")))

    private fun applied(vararg steps: Pair<Int, String>, kind: String? = "resync") =
        steps.map { (n, name) -> AppliedStep(n, name, kind, "2025-06-0${n % 9 + 1} 00:00:00+00") }

    private fun step(n: Int, name: String, kind: String? = "resync") = TreeStep(n, name, kind, "warehouse/ops/%04d_$name.yaml".format(n))

    @Test
    fun `each step gets deploy's verdict`() {
        val r = diff.compare(
            Ledger.WAREHOUSE_OPS,
            tree = listOf(step(41, "seed"), step(43, "late_low"), step(45, "next"), step(46, "odd", kind = "rebuild")),
            applied = applied(40 to "old", 41 to "seed", 44 to "latest"),
        )
        r.steps.associate { it.number to it.state } shouldBe mapOf(
            40 to StepState.PRUNED, 41 to StepState.APPLIED, 43 to StepState.BELOW_HIGHEST,
            44 to StepState.PRUNED, 45 to StepState.PENDING, 46 to StepState.UNKNOWN_KIND,
        )
        r.highestApplied shouldBe 44
        r.nextFree shouldBe 47
        r.blocking.map { it.number } shouldContainExactly listOf(43, 46)
        r.steps.first { it.number == 43 }.detail shouldBe "highest applied is 0044; use 0045 or above"
    }

    @Test
    fun `reused numbers, twins and edited kinds`() {
        val r = diff.compare(
            Ledger.WAREHOUSE_OPS,
            tree = listOf(step(50, "renamed"), step(51, "twin_a"), step(51, "twin_b"), step(49, "first", kind = "bootstrap")),
            applied = applied(49 to "first", 50 to "original"),
        )
        r.steps.first { it.number == 50 }.let {
            it.state shouldBe StepState.NUMBER_TAKEN
            it.detail shouldBe "applied as 'original'"
        }
        r.steps.filter { it.number == 51 }.map { it.state }.toSet() shouldBe setOf(StepState.DUPLICATE_NUMBER)
        r.steps.first { it.number == 49 }.state shouldBe StepState.KIND_DIFFERS
        r.blocking.size shouldBe 3
    }

    @Test
    fun `migrations have no kinds and an empty ledger takes any number`() {
        val r = diff.compare(Ledger.MIGRATIONS, listOf(TreeStep(32, "add_x", null, "warehouse/migrations/0032_add_x.sql")), emptyList())
        r.steps.single().state shouldBe StepState.PENDING
        r.highestApplied shouldBe null
        r.nextFree shouldBe 33
        val text = LedgerDiffText.render(r)
        text shouldContain "highest applied none; next free number 0033"
        text shouldContain "0032 add_x"
    }

    @Test
    fun `the text shows what needs attention and counts the rest`() {
        val r = diff.compare(Ledger.WAREHOUSE_OPS, listOf(step(41, "seed"), step(43, "late_low")), applied(40 to "old", 41 to "seed", 44 to "x"))
        val text = LedgerDiffText.render(r)
        text shouldContain "! 0043 late_low"
        text shouldNotContain "0041 seed"
        text shouldContain "1 applied in the tree, 2 applied and pruned, 0 pending, 1 deploy would refuse"
        LedgerDiffText.render(r, all = true) shouldContain "0041 seed"
    }

    @Test
    fun `two warehouses' records side by side`() {
        val d = diff.between(applied(1 to "a", 2 to "b", 3 to "c"), applied(1 to "a", 2 to "bee", 4 to "d"))
        d.onlyLeft.map { it.number } shouldBe listOf(3)
        d.onlyRight.map { it.number } shouldBe listOf(4)
        d.conflicting.map { it.first.number } shouldBe listOf(2)
        val text = LedgerDiffText.renderBetween(Ledger.WAREHOUSE_OPS, d, "this tree", "production")
        text shouldContain "0003 c"
        text shouldContain "only in this tree"
        text shouldContain "! 0002 b in this tree, bee in production"
        diff.between(applied(1 to "a"), applied(1 to "a")).same shouldBe true
    }

    @Test
    fun `step files are read from the tree, unreadable ones reported`() {
        val root = Files.createTempDirectory("cdcledger")
        try {
            val ops = Files.createDirectories(root.resolve("warehouse/ops"))
            val mig = Files.createDirectories(root.resolve("warehouse/migrations"))
            Files.writeString(ops.resolve("0060_ok.yaml"), "kind: resync\ntables: [refunds]\n")
            Files.writeString(ops.resolve("0061_nokind.yaml"), "tables: [refunds]\n")
            Files.writeString(ops.resolve("0062_broken.yaml"), "kind: [unclosed\n")
            Files.writeString(ops.resolve("README.md"), "not a step\n")
            Files.writeString(mig.resolve("0070_add.sql"), "ALTER TABLE raw.refunds ADD COLUMN x INTEGER;\n")
            Files.writeString(mig.resolve("0071_wrong.yaml"), "kind: resync\n")
            val tree = LedgerInputs.tree(root, Ledger.WAREHOUSE_OPS)
            tree.map { it.number } shouldBe listOf(60, 61, 62)
            tree[0].kind shouldBe "resync"
            tree[1].problem shouldBe "no 'kind'"
            (tree[2].problem != null) shouldBe true
            LedgerInputs.tree(root, Ledger.MIGRATIONS).map { it.file } shouldBe listOf("warehouse/migrations/0070_add.sql")
            LedgerInputs.tree(root, Ledger.SOURCE_OPS) shouldBe emptyList()
            diff.compare(Ledger.WAREHOUSE_OPS, tree, emptyList()).blocking.map { it.state } shouldBe listOf(StepState.UNREADABLE, StepState.UNREADABLE)
        } finally {
            root.toFile().deleteRecursively()
        }
    }

    @Test
    fun `applied records come from the warehouse's ledger tables`() {
        ScratchWarehouse.create().use { wh ->
            wh.execute("INSERT INTO meta.ops_applied VALUES (80, 'first_fix', 'resync', TIMESTAMPTZ '2025-04-01 00:00:00+00')")
            val reader = FileReader(wh)
            LedgerInputs.warehouseOpsApplied(reader).single().let {
                it.number shouldBe 80
                it.kind shouldBe "resync"
            }
            val migrations = LedgerInputs.migrationsApplied(reader)
            migrations.map { it.number } shouldBe Migrations(wh, com.fernbrook.cdc.testkit.TestRepo.root().resolve("warehouse/migrations")).applied().keys.toList()
        }
    }
}
