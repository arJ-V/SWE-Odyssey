package com.fernbrook.cdc.parity

import com.fernbrook.cdc.policy.ColumnDecisions
import com.fernbrook.cdc.policy.TableEntry
import com.fernbrook.cdc.policy.TablePolicy
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import java.math.BigDecimal
import java.sql.Timestamp
import java.time.Instant
import java.time.OffsetDateTime

/** The parts of parity that need no database: canonical values, key order, the report. */
class ParityReportTest {
    @Test
    fun `values compare by what they mean, not how they print`() {
        Parity.canonical(BigDecimal("12.50")) shouldBe Parity.canonical(BigDecimal("12.5"))
        Parity.canonical(BigDecimal("1200")) shouldBe "1200"
        Parity.canonical(12.5) shouldBe "12.5"
        Parity.canonical(12.5f) shouldBe "12.5"
        Parity.canonical(7L) shouldBe "7"
        Parity.canonical(null) shouldBe null
        val at = Instant.parse("2025-03-04T12:00:00.123456789Z")
        Parity.canonical(OffsetDateTime.parse("2025-03-04T13:00:00.123456+01:00")) shouldBe "2025-03-04T12:00:00.123456Z"
        Parity.canonical(Timestamp.from(at)) shouldBe "2025-03-04T12:00:00.123456Z"
    }

    @Test
    fun `numeric keys sort as numbers, others as text, composite keys by their text`() {
        listOf("10", "9", "100", "b", "a").sortedWith(Parity.KeyOrder) shouldBe listOf("9", "10", "100", "a", "b")
        val t = TablePolicy("lines", TableEntry(source = "app.lines", key = listOf("order_id", "line_no"), columns = ColumnDecisions(allow = listOf("order_id", "line_no"))))
        Parity.keyOf(t, mapOf("order_id" to "4", "line_no" to "2")) shouldBe "4|2"
        Parity.keyOf(t, mapOf("order_id" to "4")) shouldBe "4|NULL"
    }

    @Test
    fun `the report says OK or DRIFT per table and caps every list`() {
        val clean = TableParity("refunds", 3, 3, emptyList(), emptyList(), emptyList())
        val drift = TableParity(
            "invoices", 60, 58,
            missingInWarehouse = (1..55).map { it.toString() },
            notAtSource = listOf("900"),
            mismatches = (1..4).map { Mismatch(it.toString(), "status", "paid", "issued") },
        )
        val text = ParityReport.render(listOf(clean, drift), limit = 3)
        text shouldContain "refunds: source 3 row(s), warehouse 3 row(s): OK\n"
        text shouldContain "invoices: source 60 row(s), warehouse 58 row(s): DRIFT\n"
        text shouldContain "  55 row(s) at the source not in the warehouse: 1, 2, 3, ... (52 more)\n"
        text shouldContain "  1 row(s) in the warehouse not at the source: 900\n"
        text shouldContain "  4 value(s) differ:\n"
        text shouldContain "    invoices[1].status: source paid, warehouse issued\n"
        text shouldContain "    ... (1 more)\n"
        text shouldNotContain "invoices[4]"
        clean.clean shouldBe true
        drift.clean shouldBe false
    }
}
