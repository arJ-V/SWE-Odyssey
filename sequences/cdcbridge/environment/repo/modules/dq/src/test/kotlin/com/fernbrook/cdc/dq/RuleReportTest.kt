package com.fernbrook.cdc.dq

import com.fernbrook.cdc.testkit.ScratchWarehouse
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.collections.shouldNotContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldEndWith
import org.junit.jupiter.api.Test

/**
 * The per-team dq report (ADR 0026): rule metadata from the rule files, the grouped text and the
 * TSV built from results, and the violating-row sample. Results are built by hand here, so the
 * report's layout is tested without depending on what any rule finds.
 */
class RuleReportTest {
    private fun rule(name: String, severity: String = "error") = Rule(name, "$name description", "SELECT 1 WHERE false", severity)

    private fun result(name: String, violations: Long, severity: String = "error", error: String? = null) =
        RuleResult(rule(name, severity), violations, error)

    private val info = mapOf(
        "a_ok" to RuleInfo("a_ok", "finance", "raw.invoices", "error", ""),
        "b_fail" to RuleInfo("b_fail", "finance", "raw.payments", "error", ""),
        "c_warn" to RuleInfo("c_warn", "finance", null, "warn", ""),
        "d_error" to RuleInfo("d_error", "support", "raw.support_tickets", "error", ""),
        "e_ok" to RuleInfo("e_ok", "support", "raw.support_tickets", "error", ""),
    )

    private val results = listOf(
        result("a_ok", 0), result("c_warn", 2, "warn"), result("b_fail", 3),
        result("d_error", 0, error = "Catalog Error: no table"), result("e_ok", 0), result("z_old", 1),
    )

    @Test
    fun `states follow severity, violations and errors`() {
        RuleReport.state(result("x", 0)) shouldBe RuleReport.State.OK
        RuleReport.state(result("x", 0, "warn")) shouldBe RuleReport.State.OK
        RuleReport.state(result("x", 4, "warn")) shouldBe RuleReport.State.WARN
        RuleReport.state(result("x", 4)) shouldBe RuleReport.State.FAIL
        RuleReport.state(result("x", 0, error = "boom")) shouldBe RuleReport.State.ERROR
    }

    @Test
    fun `the report groups by owner, failures first, and counts what passed`() {
        val text = RuleReport.render(results, info)
        text.lines().filter { it.isNotEmpty() } shouldContainExactly listOf(
            "finance",
            "  FAIL  b_fail: 3 row(s)  [raw.payments]",
            "  WARN  c_warn: 2 row(s)",
            "  1 of 3 rule(s) passed",
            "support",
            "  ERROR d_error: Catalog Error: no table  [raw.support_tickets]",
            "  1 of 2 rule(s) passed",
            RuleCatalog.UNASSIGNED,
            "  FAIL  z_old: 1 row(s)",
            "  0 of 1 rule(s) passed",
            "dq: 6 rule(s): 2 ok, 1 warned, 2 failed, 1 error(s)",
        )
    }

    @Test
    fun `a team whose rules all pass gets one line`() {
        val text = RuleReport.render(listOf(result("a_ok", 0)), info)
        text shouldBe "finance\n  1 of 1 rule(s) passed\ndq: 1 rule(s): 1 ok, 0 warned, 0 failed, 0 error(s)\n"
    }

    @Test
    fun `the tsv has one line per rule in name order, and no count for a rule that did not run`() {
        val lines = RuleReport.tsv(results, info).trimEnd().lines()
        lines.first() shouldBe "rule\towner\ttable\tseverity\tstate\tviolations"
        lines.drop(1).map { it.substringBefore('\t') } shouldContainExactly listOf("a_ok", "b_fail", "c_warn", "d_error", "e_ok", "z_old")
        lines shouldContain "d_error\tsupport\traw.support_tickets\terror\terror\t"
        lines shouldContain "c_warn\tfinance\t\twarn\twarn\t2"
        lines shouldContain "z_old\t${RuleCatalog.UNASSIGNED}\t\terror\tfail\t1"
    }

    @Test
    fun `every rule in the index has catalog information, with an owner and table where the file names them`() {
        val all = RuleCatalog.all()
        all.map { it.name } shouldContainExactly DataQuality.rules().map { it.name }
        all.filter { it.severity !in setOf("error", "warn") }.shouldBeEmpty()
        // rules written before owners existed report as unassigned; the newer ones name both
        val owned = all.filter { it.owner != null }
        owned.filter { it.table == null }.map { it.name }.shouldBeEmpty()
    }

    @Test
    fun `rules on a relation, and the history rules for any history table`() {
        val onInvoices = RuleCatalog.on("RAW.INVOICES").map { it.name }
        onInvoices shouldContain "invoices_due_on_or_after_issue"
        onInvoices shouldNotContain "hist_ops_known"
        RuleCatalog.on("hist.payments_changes").map { it.name } shouldContain "hist_ops_known"
        RuleCatalog.on("raw.no_such_table").shouldBeEmpty()
    }

    @Test
    fun `a sample is the rule's first rows in its own order`() {
        ScratchWarehouse.create().use { wh ->
            wh.executeScript(
                """
                INSERT INTO raw.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on) VALUES
                  (1, 7, 'INV-1', 'GBP', -5.00, 0, 'issued', '2025-03-01 12:00:00+00', '2025-03-31'),
                  (2, 7, 'INV-2', 'GBP', -6.00, 0, 'issued', '2025-03-01 12:00:00+00', '2025-03-31'),
                  (3, 7, 'INV-3', 'GBP', 7.00, 0, 'issued', '2025-03-01 12:00:00+00', '2025-03-31');
                """.trimIndent(),
            )
            val r = Rule("negative", "negative totals", "SELECT id, total_amount FROM raw.invoices WHERE total_amount < 0 ORDER BY id DESC;", "error")
            val rows = RuleReport.sample(wh, r, limit = 1)
            rows.map { it["id"].toString() } shouldContainExactly listOf("2")
            RuleReport.sample(wh, r, limit = 5).map { it["id"].toString() } shouldContainExactly listOf("2", "1")
            shouldThrow<IllegalArgumentException> { RuleReport.sample(wh, r, limit = 0) }.message shouldEndWith "positive"
        }
    }
}
