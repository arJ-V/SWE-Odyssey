package com.fernbrook.cdc.exports

import com.fernbrook.cdc.marts.MartBuilder
import com.fernbrook.cdc.testkit.ScratchWarehouse
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Files
import java.nio.file.Path
import java.time.LocalDate

/**
 * The files the finance, catalogue and legal exports write for a business date, on a small
 * warehouse: which rows each takes for the date, in which order, under which header.
 */
class NewExportsTest {
    private val wh = ScratchWarehouse.create().also { MartBuilder.build(it) }

    @TempDir
    lateinit var dir: Path

    @AfterEach
    fun close() = wh.close()

    private fun write(name: String, date: String): List<String> {
        val out = dir.resolve("$name.csv")
        Exports.write(wh, name, LocalDate.parse(date), out)
        return Files.readAllLines(out)
    }

    private fun ledger() {
        wh.execute(
            "INSERT INTO raw.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on) VALUES " +
                "(1, 7, 'INV-1', 'GBP', 120.00, 20.00, 'paid', '2025-02-27 12:00:00+00', '2025-03-29'), " +
                "(2, 7, 'INV-2', 'GBP', 60.00, 10.00, 'issued', '2025-03-02 12:00:00+00', '2025-04-01'), " +
                "(3, 8, 'INV-3', 'EUR', 240.00, 40.00, 'issued', '2025-01-02 12:00:00+00', '2025-02-01')",
        )
        wh.execute(
            "INSERT INTO raw.payments (id, invoice_id, method, amount, status, authorized_at, captured_at, settled_at) VALUES " +
                "(10, 1, 'card', 120.00, 'settled', '2025-02-27 13:00:00+00', '2025-02-28 12:00:00+00', '2025-03-01 12:00:00+00'), " +
                "(11, 3, 'card', 40.00, 'settled', '2025-01-03 12:00:00+00', '2025-01-04 12:00:00+00', '2025-03-03 12:00:00+00')",
        )
        wh.execute("INSERT INTO raw.refunds (id, payment_id, amount, status, created_at) VALUES (20, 10, 12.00, 'completed', '2025-03-02 12:00:00+00')")
    }

    @Test
    fun `cash flow is the month to date`() {
        ledger()
        write("cash-flow", "2025-03-02") shouldBe listOf(
            "day,currency,settlements,amount_in,refunds,amount_out,net,cumulative_net",
            "2025-03-01,GBP,1,120.00,0,0.00,120.00,120.00",
            "2025-03-02,GBP,0,0.00,1,12.00,-12.00,108.00",
        )
        write("cash-flow", "2025-02-28") shouldBe listOf("day,currency,settlements,amount_in,refunds,amount_out,net,cumulative_net")
    }

    @Test
    fun `the VAT return is the date's quarter`() {
        ledger()
        val lines = write("vat-return", "2025-03-31")
        lines.first() shouldBe "quarter,currency,invoices,net_sales,output_vat,credit_notes,credit_vat,refunds,refund_vat,vat_due"
        lines.drop(1).map { it.split(',').take(5).joinToString(",") } shouldBe listOf(
            "2025-01-01,EUR,1,200.00,40.00",
            "2025-01-01,GBP,2,150.00,30.00",
        )
        lines.drop(1).first { it.contains("GBP") }.split(',').last() shouldBe "28.00"
    }

    @Test
    fun `receivables are the open invoices issued by the date, most overdue first`() {
        ledger()
        val lines = write("receivables-detail", "2025-03-02")
        lines.first() shouldBe "invoice_id,number,customer_id,currency,issued_on,due_on,days_past_due,bucket,total_amount,paid_amount,open_amount,last_paid_at"
        lines.drop(1).map { it.split(',').let { f -> "${f[0]} ${f[6]} ${f[7]} ${f[10]}" } } shouldBe listOf(
            "3 29 1-30 200.00",
            "2 -30 current 60.00",
        )
        write("receivables-detail", "2025-01-31").drop(1).map { it.substringBefore(',') } shouldBe listOf("3")
    }

    @Test
    fun `price changes are the date's list price changes`() {
        wh.execute(
            "INSERT INTO dump.catalogue_daily (business_date, product_id, region, account_id, price, price_source) VALUES " +
                "('2025-03-01', 1, 'north', NULL, 10.00, 'list'), ('2025-03-02', 1, 'north', NULL, 12.00, 'list'), " +
                "('2025-03-01', 1, 'south', NULL, 11.00, 'list'), ('2025-03-02', 1, 'south', NULL, 11.00, 'list'), " +
                "('2025-03-01', 2, 'north', NULL, 4.00, 'list'), ('2025-03-03', 2, 'north', NULL, 3.00, 'list')",
        )
        write("price-changes", "2025-03-02") shouldBe listOf(
            "product_id,region,previous_price,price,change_pct",
            "1,north,10.00,12.00,20.0",
        )
    }

    @Test
    fun `renewals due are the contracts ending in the 90 days from the date`() {
        wh.execute(
            "INSERT INTO raw.contracts (id, customer_id, title, status, terms, value, starts_on, ends_on, updated_at) VALUES " +
                "(1, 101, 'Supply', 'active', 'Clauses', 500.00, '2024-04-01', '2025-04-01', '2025-03-01 12:00:00+00'), " +
                "(2, 102, 'Toner', 'active', NULL, 900.00, '2024-06-01', '2025-05-29', '2025-02-01 12:00:00+00'), " +
                "(3, 103, 'Paper', 'active', 'Clauses', 100.00, '2024-07-01', '2025-05-30', '2025-02-01 12:00:00+00'), " +
                "(4, 104, 'Desks', 'active', 'Clauses', 100.00, '2024-07-01', '2025-02-28', '2025-02-01 12:00:00+00')",
        )
        val lines = write("renewals-due", "2025-03-01")
        lines.first() shouldBe "contract_id,customer_id,title,status,value,ends_on,term_days,terms_on_file,terms_length,last_event_at"
        lines.drop(1).map { it.split(',').let { f -> "${f[0]} ${f[5]} ${f[7]}" } } shouldBe listOf(
            "1 2025-04-01 true",
            "2 2025-05-29 false",
        )
    }
}
