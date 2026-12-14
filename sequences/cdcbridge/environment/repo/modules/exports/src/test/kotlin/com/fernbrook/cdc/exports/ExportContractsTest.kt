package com.fernbrook.cdc.exports

import com.fernbrook.cdc.marts.MartBuilder
import com.fernbrook.cdc.testkit.ScratchWarehouse
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainAll
import io.kotest.matchers.collections.shouldNotContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/**
 * Export contracts on an empty warehouse with every mart built: each export's declared header is
 * what its query returns, each has an owning team, and none reads the bridge's bookkeeping.
 */
class ExportContractsTest {
    private val wh = ScratchWarehouse.create().also { MartBuilder.build(it) }

    @AfterEach
    fun close() = wh.close()

    @Test
    fun `every shipped export keeps its contract`() {
        ExportContracts.check(wh).shouldBeEmpty()
    }

    @Test
    fun `the exports added for finance, catalogue and legal declare their columns`() {
        val declared = ExportContracts.all().filter { it.columns != null }.map { it.name }
        declared shouldContainAll listOf("cash-flow", "vat-return", "receivables-detail", "price-changes", "renewals-due")
    }

    @Test
    fun `a renamed, missing or reordered column breaks the contract`() {
        val query = "SELECT day, currency, net FROM marts.cash_flow_daily WHERE day = :date"
        fun problems(columns: List<String>) =
            ExportContracts.checkOne(wh, ExportContract("probe", "finance", columns, query)).map { it.toString() }

        problems(listOf("day", "currency", "net")).shouldBeEmpty()
        problems(listOf("day", "currency", "net_amount")).single() shouldBe
            "exports/probe.yaml: declared but not returned: net_amount; returned but not declared: net"
        problems(listOf("day", "net", "currency")).single() shouldContain "columns out of order: returns day, currency, net"
        problems(listOf("day", "currency")).single() shouldContain "returned but not declared: net"
    }

    @Test
    fun `an unknown owner, a read of meta and a query that does not run are problems`() {
        ExportContracts.checkOne(wh, ExportContract("probe", "sales", null, "SELECT 1 AS x")).single().what shouldContain "owner 'sales'"
        ExportContracts.checkOne(wh, ExportContract("probe", "finance", null, "SELECT * FROM meta.checkpoints"))
            .map { it.what } shouldContain "reads meta.checkpoints"
        ExportContracts.checkOne(wh, ExportContract("probe", "finance", null, "SELECT nope FROM marts.cash_flow_daily"))
            .single().what shouldContain "query does not run"
    }

    @Test
    fun `readers of a table include exports built on marts that read it`() {
        val byTerms = ExportContracts.readers("raw.contracts", "terms").map { it.first.name }
        byTerms shouldContain "contract-archive"
        byTerms shouldContain "renewals-due"
        val bySupport = ExportContracts.readers("raw.support_tickets").map { it.first.name }
        bySupport shouldContain "helpdesk-sla"
        bySupport shouldNotContain "cash-flow"
        ExportContracts.readers("raw.payments").first { it.first.name == "cash-flow" }.second shouldBe
            "reads marts.cash_flow_daily, built on raw.payments"
    }
}
