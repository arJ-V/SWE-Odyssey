package com.fernbrook.cdc.marts

import com.fernbrook.cdc.marts.MartFixture.Companion.row
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/**
 * The finance marts added for treasury, collections and the VAT return, on small hand-made
 * ledgers. Each test states the rows the mart must give; amounts are compared without trailing
 * zeros (MartFixture.values).
 */
class FinanceMartsTest {
    private val fx = MartFixture()

    @AfterEach
    fun close() = fx.close()

    private fun invoice(id: Long, issued: String, total: String, tax: String = "0.00", status: String = "issued",
                        currency: String = "GBP", customer: Long = 7, due: String? = null) = row(
        "id" to id, "customer_id" to customer, "number" to "INV-$id", "currency" to currency, "total_amount" to total,
        "tax_amount" to tax, "fx_rate" to "1.0000", "status" to status, "issued_at" to "$issued 12:00:00+00", "due_on" to due,
    )

    private fun payment(id: Long, invoice: Long, amount: String, status: String, authorized: String = "2025-03-01",
                        captured: String? = null, settled: String? = null, method: String = "card") = row(
        "id" to id, "invoice_id" to invoice, "method" to method, "amount" to amount, "status" to status,
        "authorized_at" to "$authorized 12:00:00+00",
        "captured_at" to captured?.let { "$it 12:00:00+00" }, "settled_at" to settled?.let { "$it 12:00:00+00" },
    )

    private fun refund(id: Long, payment: Long, amount: String, created: String, status: String = "completed") = row(
        "id" to id, "payment_id" to payment, "amount" to amount, "status" to status, "created_at" to "$created 12:00:00+00",
    )

    @Test
    fun `cash flow books settlements and completed refunds on their own days, per invoice currency`() {
        fx.insert("raw.invoices", invoice(1, "2025-03-01", "150.00"), invoice(2, "2025-03-01", "50.00", currency = "EUR"))
        fx.insert(
            "raw.payments",
            payment(10, 1, "120.00", "settled", captured = "2025-03-03", settled = "2025-03-04"),
            payment(11, 1, "30.00", "settled", captured = "2025-03-04", settled = "2025-03-05"),
            payment(12, 2, "50.00", "settled", captured = "2025-03-03", settled = "2025-03-04"),
            payment(13, 1, "80.00", "captured", captured = "2025-03-04"),
            // an invoice the warehouse does not have: kept, with no currency
            payment(14, 99, "7.00", "settled", captured = "2025-03-04", settled = "2025-03-05"),
        )
        fx.insert("raw.refunds", refund(20, 10, "20.00", "2025-03-05"), refund(21, 10, "5.00", "2025-03-05", status = "pending"))

        fx.values("SELECT * FROM marts.cash_flow_daily ORDER BY day, currency NULLS LAST") shouldBe listOf(
            listOf("2025-03-04", "EUR", "1", "50", "0", "0", "50", "50"),
            listOf("2025-03-04", "GBP", "1", "120", "0", "0", "120", "120"),
            listOf("2025-03-05", "GBP", "1", "30", "1", "20", "10", "130"),
            listOf("2025-03-05", null, "1", "7", "0", "0", "7", "7"),
        )
    }

    @Test
    fun `cash flow has a day with only refunds`() {
        fx.insert("raw.invoices", invoice(1, "2025-03-01", "100.00"))
        fx.insert("raw.payments", payment(10, 1, "100.00", "settled", captured = "2025-03-02", settled = "2025-03-03"))
        fx.insert("raw.refunds", refund(20, 10, "40.00", "2025-03-10"))
        fx.values("SELECT day, settlements, amount_in, refunds, amount_out, net, cumulative_net FROM marts.cash_flow_daily ORDER BY day") shouldBe listOf(
            listOf("2025-03-03", "1", "100", "0", "0", "100", "100"),
            listOf("2025-03-10", "0", "0", "1", "40", "-40", "60"),
        )
    }

    private fun agingLedger() {
        fx.insert(
            "raw.invoices",
            invoice(1, "2025-01-10", "100.00", due = "2025-02-09"),
            invoice(2, "2025-03-01", "200.00", due = "2025-04-30"),
            invoice(3, "2024-12-01", "300.00", status = "overdue", due = "2024-12-31"),
            invoice(4, "2025-03-01", "50.00", status = "overdue", due = "2025-03-31"),
            invoice(5, "2025-04-15", "10.00", status = "paid", due = "2025-05-15"),
            invoice(6, "2025-02-01", "75.00", status = "void", due = "2025-03-01"),
            invoice(7, "2025-01-05", "90.00", currency = "EUR", due = "2025-01-10"),
        )
        fx.insert(
            "raw.payments",
            payment(10, 1, "40.00", "settled", captured = "2025-02-01", settled = "2025-02-02"),
            payment(11, 3, "300.00", "settled", captured = "2025-01-02", settled = "2025-01-03"),
            payment(12, 4, "20.00", "captured", captured = "2025-03-10"),
            payment(13, 4, "10.00", "settled", captured = "2025-03-11", settled = "2025-03-12"),
            payment(14, 2, "200.00", "failed"),
        )
    }

    @Test
    fun `the aging detail lists each open invoice with its bucket, as of the last invoice day`() {
        agingLedger()
        fx.values(
            "SELECT invoice_id, as_of, days_past_due, bucket, total_amount, paid_amount, open_amount, payments " +
                "FROM marts.invoice_aging_detail ORDER BY invoice_id",
        ) shouldBe listOf(
            listOf("1", "2025-04-15", "65", "61-90", "100", "40", "60", "1"),
            listOf("2", "2025-04-15", "-15", "current", "200", "0", "200", "0"),
            listOf("4", "2025-04-15", "15", "1-30", "50", "30", "20", "2"),
            listOf("7", "2025-04-15", "95", "90+", "90", "0", "90", "0"),
        )
        fx.one("SELECT last_paid_at = TIMESTAMPTZ '2025-03-12 12:00:00+00' FROM marts.invoice_aging_detail WHERE invoice_id = 4") shouldBe "true"
    }

    @Test
    fun `the aging detail adds up to ar_aging, bucket by bucket`() {
        agingLedger()
        fx.values(
            """
            SELECT coalesce(a.bucket, d.bucket), coalesce(a.currency, d.currency)
            FROM marts.ar_aging a
            FULL OUTER JOIN (SELECT bucket, currency, count(*) AS invoices, sum(open_amount) AS open_amount
                             FROM marts.invoice_aging_detail GROUP BY 1, 2) d
              ON d.bucket = a.bucket AND d.currency = a.currency
            WHERE a.invoices IS DISTINCT FROM d.invoices OR a.open_amount IS DISTINCT FROM d.open_amount
            """.trimIndent(),
        ).shouldBeEmpty()
        fx.one("SELECT count(*) FROM marts.ar_aging") shouldBe "4"
    }

    @Test
    fun `payment failures count per authorization day and method, and recoveries by a later payment`() {
        fx.insert(
            "raw.payments",
            payment(1, 10, "100.00", "failed", authorized = "2025-03-03"),
            payment(2, 10, "100.00", "captured", authorized = "2025-03-04", captured = "2025-03-05"),
            payment(3, 11, "50.00", "failed", authorized = "2025-03-03"),
            payment(4, 12, "70.00", "settled", authorized = "2025-03-03", captured = "2025-03-04", settled = "2025-03-05"),
            payment(5, 13, "20.00", "settled", authorized = "2025-03-03", captured = "2025-03-03", settled = "2025-03-04", method = "transfer"),
            payment(6, 14, "30.00", "failed", authorized = "2025-03-03"),
            // a retry not yet captured does not recover the failure
            payment(7, 14, "30.00", "authorized", authorized = "2025-03-04"),
        )
        fx.values("SELECT * FROM marts.payment_failures ORDER BY authorized_on, method") shouldBe listOf(
            listOf("2025-03-03", "card", "4", "3", "180", "0.75", "1", "2"),
            listOf("2025-03-03", "transfer", "1", "0", "0", "0", "0", "0"),
            listOf("2025-03-04", "card", "2", "0", "0", "0", "0", "0"),
        )
    }

    @Test
    fun `a failed payment is not recovered by a payment authorized before it`() {
        fx.insert(
            "raw.payments",
            payment(1, 10, "100.00", "settled", authorized = "2025-03-01", captured = "2025-03-02", settled = "2025-03-03"),
            payment(2, 10, "100.00", "failed", authorized = "2025-03-04"),
        )
        fx.values("SELECT recovered, unrecovered FROM marts.payment_failures WHERE authorized_on = DATE '2025-03-04'") shouldBe
            listOf(listOf("0", "1"))
    }

    @Test
    fun `the VAT return nets credit notes and refunds against output VAT, per quarter and currency`() {
        fx.insert(
            "raw.invoices",
            invoice(1, "2025-02-10", "120.00", tax = "20.00", status = "paid"),
            invoice(2, "2025-03-20", "60.00", tax = "10.00"),
            invoice(3, "2025-03-21", "600.00", tax = "100.00", status = "draft"),
            invoice(4, "2025-03-22", "36.00", tax = "6.00", status = "void"),
            invoice(5, "2025-03-25", "-12.00", tax = "-2.00", status = "credit"),
            invoice(6, "2025-02-11", "240.00", tax = "40.00", status = "paid", currency = "EUR"),
            invoice(7, "2025-04-02", "24.00", tax = "4.00"),
        )
        fx.insert(
            "raw.payments",
            payment(10, 1, "120.00", "settled", captured = "2025-02-11", settled = "2025-02-12"),
            payment(11, 6, "240.00", "settled", captured = "2025-02-12", settled = "2025-02-13"),
        )
        fx.insert(
            "raw.refunds",
            refund(20, 10, "33.00", "2025-04-03"),
            refund(21, 11, "24.00", "2025-03-15"),
            refund(22, 10, "12.00", "2025-03-15", status = "failed"),
        )
        fx.values("SELECT * FROM marts.vat_return ORDER BY quarter, currency") shouldBe listOf(
            listOf("2025-01-01", "EUR", "1", "200", "40", "0", "0", "1", "4", "36"),
            listOf("2025-01-01", "GBP", "2", "150", "30", "1", "2", "0", "0", "28"),
            listOf("2025-04-01", "GBP", "1", "20", "4", "0", "0", "1", "5.5", "-1.5"),
        )
    }

    @Test
    fun `the VAT return keeps exact decimals`() {
        fx.insert("raw.invoices", invoice(1, "2025-01-10", "0.30", tax = "0.10"), invoice(2, "2025-01-11", "0.30", tax = "0.10"),
            invoice(3, "2025-01-12", "0.30", tax = "0.10"))
        fx.values("SELECT typeof(output_vat), output_vat, net_sales FROM marts.vat_return") shouldBe
            listOf(listOf("DECIMAL(38,2)", "0.3", "0.6"))
    }

    @Test
    fun `customer lifetime sums each customer's issued invoices, payments and refunds per currency`() {
        fx.insert(
            "raw.invoices",
            invoice(1, "2025-01-15", "100.00", status = "paid"),
            invoice(2, "2025-01-20", "50.00"),
            invoice(3, "2025-03-02", "30.00", status = "paid"),
            invoice(4, "2025-03-05", "999.00", status = "void"),
            invoice(5, "2025-02-01", "80.00", status = "paid", currency = "EUR"),
            invoice(6, "2025-02-02", "10.00", status = "draft", customer = 8),
        )
        fx.insert(
            "raw.payments",
            payment(1, 1, "100.00", "settled", captured = "2025-01-16", settled = "2025-01-17"),
            payment(2, 3, "30.00", "captured", captured = "2025-03-03"),
            payment(3, 5, "80.00", "settled", captured = "2025-02-02", settled = "2025-02-03"),
            payment(4, 2, "50.00", "failed"),
        )
        fx.insert("raw.refunds", refund(1, 1, "25.00", "2025-01-30"))

        fx.values("SELECT * FROM marts.customer_lifetime ORDER BY customer_id, currency") shouldBe listOf(
            listOf("7", "EUR", "2025-02-01", "2025-02-01", "1", "1", "80", "80", "0", "0", "80"),
            listOf("7", "GBP", "2025-01-15", "2025-03-02", "3", "2", "180", "130", "25", "50", "60"),
        )
    }
}
