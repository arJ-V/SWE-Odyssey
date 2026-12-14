package com.fernbrook.cdc.marts

import com.fernbrook.cdc.marts.MartFixture.Companion.row
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/**
 * Model tests for the marts finance, support and legal read every day (written when the reading
 * teams asked for reviews after the 2025-05 refund double count). Each pins what a report means,
 * in terms of rows that exist: a change to what feeds a mart must keep these answers for these
 * rows. The tests name only the columns they check, so a mart may gain columns.
 */
class ReportingMartsTest {
    private val fx = MartFixture()

    @AfterEach
    fun close() = fx.close()

    private fun invoice(id: Long, issued: String, total: String, tax: String, status: String, currency: String = "GBP", due: String? = null) = row(
        "id" to id, "customer_id" to 7, "number" to "INV-$id", "currency" to currency, "total_amount" to total,
        "tax_amount" to tax, "status" to status, "issued_at" to "$issued 12:00:00+00", "due_on" to due,
    )

    @Test
    fun `revenue by month leaves void invoices out and keeps currencies apart`() {
        fx.insert(
            "raw.invoices",
            invoice(1, "2025-03-02", "120.00", "20.00", "paid"),
            invoice(2, "2025-03-20", "60.00", "10.00", "issued"),
            invoice(3, "2025-03-21", "500.00", "83.33", "void"),
            invoice(4, "2025-03-22", "240.00", "40.00", "paid", currency = "EUR"),
            invoice(5, "2025-04-01", "12.00", "2.00", "issued"),
        )
        fx.values("SELECT month, currency, invoices, revenue, tax FROM marts.revenue_by_month ORDER BY month, currency") shouldBe listOf(
            listOf("2025-03-01", "EUR", "1", "240", "40"),
            listOf("2025-03-01", "GBP", "2", "180", "30"),
            listOf("2025-04-01", "GBP", "1", "12", "2"),
        )
    }

    @Test
    fun `revenue keeps the invoices' exact amounts`() {
        fx.insert(
            "raw.invoices",
            invoice(1, "2025-03-02", "0.10", "0.02", "paid"),
            invoice(2, "2025-03-03", "0.20", "0.03", "paid"),
        )
        fx.one("SELECT CAST(revenue AS VARCHAR) FROM marts.revenue_by_month") shouldBe "0.3"
    }

    @Test
    fun `invoice status per day counts every status as the shop has it`() {
        fx.insert(
            "raw.invoices",
            invoice(1, "2025-03-02", "120.00", "20.00", "paid"),
            invoice(2, "2025-03-02", "60.00", "10.00", "issued"),
            invoice(3, "2025-03-02", "30.00", "5.00", "issued"),
            invoice(4, "2025-03-02", "30.00", "5.00", "void"),
        )
        fx.values("SELECT issued_on, status, invoices, amount FROM marts.invoice_status_daily ORDER BY status") shouldBe listOf(
            listOf("2025-03-02", "issued", "2", "90"),
            listOf("2025-03-02", "paid", "1", "120"),
            listOf("2025-03-02", "void", "1", "30"),
        )
    }

    @Test
    fun `ar aging counts only what is still owed on issued and overdue invoices`() {
        fx.insert(
            "raw.invoices",
            invoice(1, "2025-03-01", "100.00", "0.00", "issued", due = "2025-03-31"),
            invoice(2, "2025-01-01", "100.00", "0.00", "overdue", due = "2025-01-31"),
            invoice(3, "2025-01-01", "100.00", "0.00", "paid", due = "2025-01-31"),
            invoice(4, "2025-04-10", "100.00", "0.00", "issued", due = "2025-05-10"),
        )
        fx.insert(
            "raw.payments",
            row("id" to 1, "invoice_id" to 2, "amount" to "30.00", "status" to "settled"),
            row("id" to 2, "invoice_id" to 2, "amount" to "20.00", "status" to "captured"),
            row("id" to 3, "invoice_id" to 1, "amount" to "100.00", "status" to "failed"),
        )
        // as of 2025-04-10: invoice 1 is 10 days past due, invoice 2 69, invoice 4 not yet due
        fx.values("SELECT bucket, currency, invoices, open_amount FROM marts.ar_aging ORDER BY bucket") shouldBe listOf(
            listOf("1-30", "GBP", "1", "100"),
            listOf("61-90", "GBP", "1", "50"),
            listOf("current", "GBP", "1", "100"),
        )
    }

    @Test
    fun `daily captures count captures the stream received, not snapshot reads, at the payment's amount now`() {
        fx.insert(
            "raw.payments",
            row("id" to 1, "amount" to "100.00", "status" to "settled", "captured_at" to "2025-03-04 12:00:00+00"),
            row("id" to 2, "amount" to "50.00", "status" to "captured", "captured_at" to "2025-03-04 12:00:00+00"),
            row("id" to 3, "amount" to "70.00", "status" to "captured", "captured_at" to "2025-03-05 12:00:00+00"),
        )
        fx.insert(
            "hist.payments_changes",
            fx.change(10, "i", "id" to 1, "status" to "authorized"),
            fx.change(11, "u", "id" to 1, "status" to "captured", "captured_at" to "2025-03-04 12:00:00+00"),
            fx.change(12, "u", "id" to 1, "status" to "settled", "captured_at" to "2025-03-04 12:00:00+00"),
            fx.change(13, "u", "id" to 2, "status" to "captured", "captured_at" to "2025-03-04 12:00:00+00", "amount" to "55.00"),
            // a resync's read of a captured payment is not a capture
            fx.change(14, "r", "id" to 3, "status" to "captured", "captured_at" to "2025-03-05 12:00:00+00"),
        )
        fx.values("SELECT captured_on, captures, captured_amount FROM marts.daily_captures ORDER BY captured_on") shouldBe listOf(
            listOf("2025-03-04", "2", "150"),
        )
    }

    @Test
    fun `payment methods count settled payments by settlement month`() {
        fx.insert(
            "raw.payments",
            row("id" to 1, "method" to "card", "amount" to "10.00", "status" to "settled", "settled_at" to "2025-03-31 12:00:00+00"),
            row("id" to 2, "method" to "card", "amount" to "20.00", "status" to "settled", "settled_at" to "2025-04-01 12:00:00+00"),
            row("id" to 3, "method" to "card", "amount" to "40.00", "status" to "captured"),
        )
        fx.values("SELECT month, method, payments, amount FROM marts.payment_methods ORDER BY month") shouldBe listOf(
            listOf("2025-03-01", "card", "1", "10"),
            listOf("2025-04-01", "card", "1", "20"),
        )
    }

    @Test
    fun `refund rates count each refund once, however many lines its invoice has`() {
        fx.insert("raw.invoices", invoice(1, "2025-03-01", "300.00", "50.00", "paid"))
        fx.insert(
            "raw.invoice_lines",
            row("id" to 1, "invoice_id" to 1, "line_no" to 1, "amount" to "100.00"),
            row("id" to 2, "invoice_id" to 1, "line_no" to 2, "amount" to "100.00"),
            row("id" to 3, "invoice_id" to 1, "line_no" to 3, "amount" to "50.00"),
        )
        fx.insert(
            "raw.payments",
            row("id" to 1, "invoice_id" to 1, "amount" to "300.00", "status" to "settled", "settled_at" to "2025-03-02 12:00:00+00"),
            row("id" to 2, "invoice_id" to 1, "amount" to "100.00", "status" to "settled", "settled_at" to "2025-04-02 12:00:00+00"),
        )
        fx.insert(
            "raw.refunds",
            row("id" to 1, "payment_id" to 1, "amount" to "30.00", "status" to "completed", "created_at" to "2025-03-10 12:00:00+00"),
            row("id" to 2, "payment_id" to 1, "amount" to "99.00", "status" to "pending", "created_at" to "2025-03-11 12:00:00+00"),
        )
        fx.values("SELECT month, refunds, refunded, settled, refund_rate FROM marts.refund_rates ORDER BY month") shouldBe listOf(
            listOf("2025-03-01", "1", "30", "300", "0.1"),
            listOf("2025-04-01", "0", "0", "100", "0"),
        )
    }

    @Test
    fun `the contact report has one row per ticket with its masked contacts`() {
        val email = "e".repeat(64)
        val phone = "f".repeat(64)
        fx.insert(
            "raw.support_tickets",
            row("id" to 1, "channel" to "phone", "status" to "open", "priority" to "high",
                "opened_at" to "2025-03-04 12:00:00+00", "requester_phone" to phone),
            row("id" to 2, "channel" to "web", "status" to "closed", "priority" to "low",
                "opened_at" to "2025-03-05 12:00:00+00", "requester_email" to email),
        )
        fx.values("SELECT ticket_id, channel, opened_on, status, priority, email_hash, phone_hash FROM marts.support_contacts ORDER BY ticket_id") shouldBe listOf(
            listOf("1", "phone", "2025-03-04", "open", "high", null, phone),
            listOf("2", "web", "2025-03-05", "closed", "low", email, null),
        )
    }

    @Test
    fun `the contract register says whether terms are on file and when the last event was`() {
        fx.insert(
            "raw.contracts",
            row("id" to 1, "customer_id" to 101, "title" to "Supply", "status" to "active", "terms" to "1. Supply.", "value" to "10.00",
                "starts_on" to "2025-01-01", "ends_on" to "2025-12-31"),
            row("id" to 2, "customer_id" to 102, "title" to "Toner", "status" to "draft", "terms" to null, "value" to "20.00",
                "starts_on" to "2025-02-01", "ends_on" to "2026-01-31"),
        )
        fx.insert(
            "raw.contract_events",
            row("id" to 1, "contract_id" to 1, "kind" to "note", "actor" to "desk", "at" to "2025-01-02 12:00:00+00"),
            row("id" to 2, "contract_id" to 1, "kind" to "note", "actor" to "desk", "at" to "2025-02-02 12:00:00+00"),
        )
        fx.values(
            "SELECT contract_id, terms_on_file, terms_length, last_event_at = TIMESTAMPTZ '2025-02-02 12:00:00+00' " +
                "FROM marts.contract_register ORDER BY contract_id",
        ) shouldBe listOf(
            listOf("1", "true", "10", "true"),
            listOf("2", "false", null, null),
        )
    }
}
