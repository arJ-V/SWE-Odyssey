package com.fernbrook.cdc.marts

import com.fernbrook.cdc.marts.MartFixture.Companion.row
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/**
 * The edges of the new marts that a reader asked about after the first reviews: empty inputs,
 * rows a join cannot place, quarters and days with only one side, and NULLs where the shop leaves
 * a field empty. Every mart must give an empty result, never an error, on an empty warehouse.
 */
class MartEdgeCasesTest {
    private val fx = MartFixture()

    @AfterEach
    fun close() = fx.close()

    @Test
    fun `every mart is empty on an empty warehouse, except freshness, which lists its tables`() {
        for (n in MartGraph.load().nodes) {
            val rows = fx.one("SELECT count(*) FROM marts.${n.name}")
            if (n.name == "table_freshness") rows shouldBe "11" else (n.name to rows) shouldBe (n.name to "0")
        }
    }

    @Test
    fun `a refund in a quarter without sales still reduces that quarter's VAT`() {
        fx.insert(
            "raw.invoices",
            row("id" to 1, "currency" to "GBP", "total_amount" to "120.00", "tax_amount" to "20.00", "status" to "paid",
                "issued_at" to "2025-03-30 12:00:00+00"),
        )
        fx.insert("raw.payments", row("id" to 1, "invoice_id" to 1, "amount" to "120.00", "status" to "settled"))
        fx.insert(
            "raw.refunds",
            row("id" to 1, "payment_id" to 1, "amount" to "60.00", "status" to "completed", "created_at" to "2025-07-02 12:00:00+00"),
        )
        fx.values("SELECT quarter, currency, invoices, output_vat, refunds, refund_vat, vat_due FROM marts.vat_return ORDER BY quarter") shouldBe listOf(
            listOf("2025-01-01", "GBP", "1", "20", "0", "0", "20"),
            listOf("2025-07-01", "GBP", "0", "0", "1", "10", "-10"),
        )
    }

    @Test
    fun `a refund of an invoice with a zero total gives back no VAT and does not fail`() {
        fx.insert(
            "raw.invoices",
            row("id" to 1, "currency" to "GBP", "total_amount" to "0.00", "tax_amount" to "0.00", "status" to "issued",
                "issued_at" to "2025-03-30 12:00:00+00"),
        )
        fx.insert("raw.payments", row("id" to 1, "invoice_id" to 1, "amount" to "1.00", "status" to "settled"))
        fx.insert("raw.refunds", row("id" to 1, "payment_id" to 1, "amount" to "1.00", "status" to "completed", "created_at" to "2025-03-31 12:00:00+00"))
        fx.values("SELECT refunds, refund_vat FROM marts.vat_return") shouldBe listOf(listOf("0", "0"))
    }

    @Test
    fun `cash flow leaves out payments marked settled without a settlement time`() {
        fx.insert("raw.payments", row("id" to 1, "amount" to "10.00", "status" to "settled"))
        fx.values("SELECT * FROM marts.cash_flow_daily").shouldBeEmpty()
    }

    @Test
    fun `customer lifetime nets a credit note into the invoiced amount`() {
        fx.insert(
            "raw.invoices",
            row("id" to 1, "customer_id" to 7, "currency" to "GBP", "total_amount" to "100.00", "status" to "issued",
                "issued_at" to "2025-03-01 12:00:00+00"),
            row("id" to 2, "customer_id" to 7, "currency" to "GBP", "total_amount" to "-20.00", "status" to "credit",
                "issued_at" to "2025-03-05 12:00:00+00"),
            row("id" to 3, "customer_id" to null, "currency" to "GBP", "total_amount" to "50.00", "status" to "issued",
                "issued_at" to "2025-03-05 12:00:00+00"),
        )
        fx.values("SELECT customer_id, invoices, invoiced_amount, unpaid_amount, average_invoice FROM marts.customer_lifetime") shouldBe
            listOf(listOf("7", "2", "80", "80", "40"))
    }

    @Test
    fun `a ticket without a status stays in the backlog`() {
        fx.insert(
            "raw.support_tickets",
            row("id" to 1, "channel" to "web", "priority" to "low", "status" to null, "opened_at" to "2025-03-01 12:00:00+00"),
        )
        fx.values("SELECT channel, tickets FROM marts.ticket_backlog") shouldBe listOf(listOf("web", "1"))
    }

    @Test
    fun `a ticket closed with no history and no close time has no response`() {
        fx.insert(
            "raw.support_tickets",
            row("id" to 1, "channel" to "web", "priority" to "high", "status" to "closed", "opened_at" to "2025-03-01 12:00:00+00"),
        )
        fx.values("SELECT response_source, first_response_at, within_target FROM marts.first_response") shouldBe
            listOf(listOf(null, null, null))
    }

    @Test
    fun `renewals take the as-of day from the contracts, not from their events`() {
        fx.insert(
            "raw.contracts",
            row("id" to 1, "status" to "active", "starts_on" to "2025-01-01", "ends_on" to "2025-06-30",
                "updated_at" to "2025-03-01 12:00:00+00"),
        )
        fx.insert("raw.contract_events", row("id" to 1, "contract_id" to 1, "at" to "2025-05-01 12:00:00+00"))
        fx.values("SELECT as_of, days_to_end, renewal_window FROM marts.contract_renewals") shouldBe
            listOf(listOf("2025-03-01", "121", "91-180"))
    }

    @Test
    fun `a price that comes back after a gap is compared with its last day present`() {
        fx.insert(
            "dump.catalogue_daily",
            row("business_date" to "2025-03-01", "product_id" to 1, "region" to "west", "price" to "8.00", "price_source" to "list"),
            row("business_date" to "2025-03-10", "product_id" to 1, "region" to "west", "price" to "8.00", "price_source" to "list"),
            row("business_date" to "2025-03-20", "product_id" to 1, "region" to "west", "price" to "6.00", "price_source" to "list"),
        )
        fx.values("SELECT business_date, previous_price, price, change_pct, gap_days FROM marts.price_changes") shouldBe
            listOf(listOf("2025-03-20", "8", "6", "-25", "10"))
    }

    @Test
    fun `contract and event history count like every other table`() {
        fx.insert("hist.contracts_changes", fx.change(1, "u", "id" to 1, synced = "2025-03-04 12:00:00+00"))
        fx.insert("hist.contract_events_changes", fx.change(1, "i", "id" to 1, synced = "2025-03-04 12:00:00+00"))
        fx.values("SELECT table_name, changes, transactions FROM marts.apply_throughput ORDER BY table_name") shouldBe listOf(
            listOf("contract_events", "1", "1"),
            listOf("contracts", "1", "1"),
        )
    }
}
