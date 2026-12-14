package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.testkit.ScratchWarehouse
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldStartWith
import org.junit.jupiter.api.Test

class QueryPlanTest {
    private val estimated = """
        [
            {
                "name": "HASH_JOIN",
                "children": [
                    {
                        "name": "SEQ_SCAN ",
                        "children": [],
                        "extra_info": {
                            "Text": "refunds_changes",
                            "Projections": ["payment_id", "amount"],
                            "Estimated Cardinality": "250000"
                        }
                    },
                    {
                        "name": "SEQ_SCAN ",
                        "children": [],
                        "extra_info": {
                            "Text": "payments",
                            "Filters": "status='authorized' AND status IS NOT NULL",
                            "Estimated Cardinality": "4000"
                        }
                    }
                ],
                "extra_info": {
                    "Join Type": "INNER",
                    "Conditions": "payment_id = id",
                    "Estimated Cardinality": "9000"
                }
            }
        ]
    """.trimIndent()

    private val analyzed = """
        {"latency": 1.25, "children": [{"operator_type": "EXPLAIN_ANALYZE", "operator_timing": 0.0, "children": [
            {"operator_type": "UNGROUPED_AGGREGATE", "operator_cardinality": 1, "operator_timing": 0.05,
             "extra_info": {"Aggregates": "count_star()"}, "children": [
                {"operator_type": "TABLE_SCAN", "operator_cardinality": 800000, "operator_rows_scanned": 800000,
                 "operator_timing": 0.95, "extra_info": {"Text": "invoices_changes"}, "children": []}]}]}]}
    """.trimIndent()

    @Test
    fun `estimated plans keep tables, filters and estimates`() {
        val plan = QueryPlan.estimated(estimated)
        plan.analyzed shouldBe false
        val scans = plan.nodes().filter { it.isScan }.toList()
        scans.map { it.table } shouldBe listOf("refunds_changes", "payments")
        scans[0].info["Projections"] shouldBe "payment_id, amount"
        scans[1].estimatedRows shouldBe 4000
        val text = PlanText.render(plan)
        text shouldStartWith "HASH_JOIN  INNER  on payment_id = id  ~9,000 rows\n"
        text shouldContain "├─ SEQ_SCAN refunds_changes  ~250,000 rows"
        text shouldContain "└─ SEQ_SCAN payments  ~4,000 rows"
        text shouldContain "filters: status='authorized' AND status IS NOT NULL"
        text shouldContain "note: reads every row of refunds_changes, about 250,000 (history keeps every change"
    }

    @Test
    fun `analyzed plans keep rows and time and drop the profiler's operator`() {
        val plan = QueryPlan.analyzed(analyzed)
        plan.roots.single().name shouldBe "UNGROUPED_AGGREGATE"
        plan.totalSeconds shouldBe 1.25
        val scan = plan.nodes().first { it.isScan }
        scan.rows shouldBe 800000
        scan.rowsScanned shouldBe 800000
        val notes = PlanText.notes(plan)
        notes shouldContain "TABLE_SCAN invoices_changes takes 95% of the operators' time"
        PlanText.render(plan) shouldContain "800,000 rows, scanned 800,000  0.9500 s"
    }

    @Test
    fun `json is parsed exactly`() {
        PlanJson.parse("""{"a": [1, -2.5e1, "x\"y\\nA", true, false, null], "b": {}}""") shouldBe
            mapOf("a" to listOf(1L, -25.0, "x\"y\\nA", true, false, null), "b" to emptyMap<String, Any?>())
        shouldThrow<IllegalArgumentException> { PlanJson.parse("[1, 2") }
        shouldThrow<IllegalArgumentException> { PlanJson.parse("{} x") }
    }

    @Test
    fun `explain runs against the warehouse and analyze takes reads only`() {
        ScratchWarehouse.create().use { wh ->
            wh.execute("INSERT INTO raw.invoices (id, status) VALUES (1, 'open'), (2, 'paid')")
            val explainer = Explainer(FileReader(wh))
            val plan = explainer.explain("SELECT count(*) FROM raw.invoices WHERE status = 'open'", analyze = false)
            plan.nodes().any { it.isScan && it.table == "invoices" } shouldBe true
            val run = explainer.explain("SELECT count(*) FROM raw.invoices", analyze = true)
            run.analyzed shouldBe true
            run.nodes().any { it.isScan } shouldBe true
            val e = shouldThrow<IllegalArgumentException> { explainer.explain("DELETE FROM raw.invoices", analyze = true) }
            e.message shouldContain "changes rows"
            explainer.explain("DELETE FROM raw.invoices WHERE id = 1", analyze = false).roots.isNotEmpty() shouldBe true
        }
    }

    @Test
    fun `the plan's json survives a version 1 answer`() {
        val v1 = "OK\nexplain_key\texplain_value\nphysical_plan\t[\n    {\n        \"name\": \"SEQ_SCAN \",\n        \"children\": [],\n" +
            "        \"extra_info\": {\"Text\": \"t\"}\n    }\n]\n"
        val table = AdminAnswer.parse(v1).table
        table.rows.size shouldBe 1
        QueryPlan.estimated(table.rows[0][1]!!).roots.single().table shouldBe "t"
    }
}
