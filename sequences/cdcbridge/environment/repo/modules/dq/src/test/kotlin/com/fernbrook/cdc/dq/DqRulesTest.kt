package com.fernbrook.cdc.dq

import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.TestRepo
import com.fernbrook.cdc.warehouse.SqlScript
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.assertions.withClue
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainAll
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import java.nio.file.Files

/**
 * Every data-quality rule on a scratch warehouse: each runs on the empty schema, passes on a small
 * consistent ledger, and catches the row it exists for. Two rules read marts, so the marts are
 * built from this tree's SQL (dq does not depend on the marts module; `cdcctl verify` builds them
 * the same way before it runs the rules).
 */
class DqRulesTest {
    private var wh: Warehouse = fresh()

    @AfterEach
    fun close() = wh.close()

    private fun fresh(): Warehouse = ScratchWarehouse.create().also { buildMarts(it) }

    private fun buildMarts(wh: Warehouse) {
        val dir = TestRepo.root().resolve("modules/marts/src/main/resources/marts")
        for (line in Files.readAllLines(dir.resolve("index.txt"))) {
            val name = line.substringBefore('#').trim()
            if (name.isEmpty()) continue
            SqlScript.split(Files.readString(dir.resolve("$name.sql"))).forEach { wh.execute(it) }
        }
    }

    private fun violations(rule: String): Long {
        val r = DataQuality.run(wh, rule).single()
        r.error shouldBe null
        return r.violations
    }

    /** A small ledger every rule accepts: two invoices, their lines, payments and a refund. */
    private fun cleanLedger() {
        wh.executeScript(
            """
            INSERT INTO raw.invoices (id, customer_id, number, currency, total_amount, tax_amount, fx_rate, status, issued_at, due_on) VALUES
              (1, 7, 'INV-1', 'GBP', 120.00, 20.00, 1.0000, 'paid', '2025-03-01 12:00:00+00', '2025-03-31'),
              (2, 8, 'INV-2', 'EUR', 60.00, 10.00, 1.1500, 'issued', '2025-03-02 12:00:00+00', '2025-04-01');
            INSERT INTO raw.invoice_lines (id, invoice_id, line_no, sku, qty, unit_amount, amount) VALUES
              (10, 1, 1, 'SKU-1', 2, 50.00, 100.00), (11, 2, 1, 'SKU-2', 1, 50.00, 50.00);
            INSERT INTO raw.payments (id, invoice_id, method, amount, status, authorized_at, captured_at, settled_at) VALUES
              (20, 1, 'card', 120.00, 'settled', '2025-03-01 13:00:00+00', '2025-03-02 12:00:00+00', '2025-03-03 12:00:00+00'),
              (21, 2, 'card', 60.00, 'authorized', '2025-03-02 13:00:00+00', NULL, NULL);
            INSERT INTO raw.refunds (id, payment_id, amount, status, created_at) VALUES (30, 20, 20.00, 'completed', '2025-03-05 12:00:00+00');
            INSERT INTO raw.support_tickets (id, channel, priority, status, opened_at, closed_at, requester_email) VALUES
              (40, 'email', 'normal', 'closed', '2025-03-01 12:00:00+00', '2025-03-02 12:00:00+00', '${"a".repeat(64)}');
            INSERT INTO raw.contracts (id, customer_id, title, status, value, starts_on, ends_on) VALUES
              (50, 7, 'Supply', 'active', 1000.00, '2025-01-01', '2025-12-31');
            INSERT INTO raw.contract_events (id, contract_id, kind, actor, at) VALUES (51, 50, 'note', 'desk', '2025-01-01 12:00:00+00');
            INSERT INTO raw.price_lists (id, product_id, region, price) VALUES (60, 1, 'north', 10.00), (61, 1, 'south', 11.00);
            INSERT INTO raw.products (id, sku, name, category, list_price) VALUES (1, 'SKU-1', 'A4 paper', 'paper', 10.00);
            INSERT INTO raw.catalogue (business_date, product_id, region, account_id, price, price_source) VALUES
              ('2025-03-04', 1, 'north', NULL, 10.00, 'list'), ('2025-03-04', 1, 'north', 500, 9.00, 'account');
            INSERT INTO hist.payments_changes (_cdc_lsn, _cdc_seq, _cdc_op, id, status) VALUES (100, 0, 'i', 20, 'authorized');
            """.trimIndent(),
        )
    }

    @Test
    fun `every rule runs on the empty schema and finds nothing`() {
        val results = DataQuality.run(wh)
        results.filter { it.error != null }.map { "${it.rule.name}: ${it.error}" }.shouldBeEmpty()
        results.filter { it.violations != 0L }.map { it.rule.name }.shouldBeEmpty()
    }

    @Test
    fun `every rule passes on a consistent ledger`() {
        cleanLedger()
        DataQuality.run(wh).filter { it.error != null || it.violations != 0L }.map { "${it.rule.name}: ${it.violations} ${it.error}" }
            .shouldBeEmpty()
    }

    /** For each rule: the statement that breaks it on top of the clean ledger, and the rows it must then report. */
    private val breaks = linkedMapOf(
        "payments_amount_positive" to ("UPDATE raw.payments SET amount = 0 WHERE id = 21" to 1L),
        "payments_captured_have_capture_time" to ("UPDATE raw.payments SET captured_at = NULL WHERE id = 20" to 1L),
        "payments_settled_have_settlement_time" to ("UPDATE raw.payments SET settled_at = NULL WHERE id = 20" to 1L),
        "payments_settled_after_capture" to ("UPDATE raw.payments SET settled_at = '2025-03-01 12:00:00+00' WHERE id = 20" to 1L),
        "refunds_reference_payments" to ("INSERT INTO raw.refunds (id, payment_id, amount, status) VALUES (31, 999, 1.00, 'completed')" to 1L),
        "refunds_amount_positive" to ("UPDATE raw.refunds SET amount = -5.00 WHERE id = 30" to 1L),
        "refunds_within_payment" to ("INSERT INTO raw.refunds (id, payment_id, amount, status) VALUES (31, 20, 100.01, 'completed')" to 1L),
        "invoices_due_on_or_after_issue" to ("UPDATE raw.invoices SET due_on = '2025-02-28' WHERE id = 1" to 1L),
        "invoices_currency_code" to ("UPDATE raw.invoices SET currency = 'gbp' WHERE id = 1" to 1L),
        "invoices_fx_rate_positive" to ("UPDATE raw.invoices SET fx_rate = 0 WHERE id = 2" to 1L),
        "invoices_tax_within_total" to ("UPDATE raw.invoices SET tax_amount = 130.00 WHERE id = 1" to 1L),
        "invoice_numbers_unique" to ("UPDATE raw.invoices SET number = 'INV-1' WHERE id = 2" to 1L),
        "support_tickets_closed_have_close_time" to ("UPDATE raw.support_tickets SET closed_at = NULL WHERE id = 40" to 1L),
        "support_tickets_closed_after_opened" to ("UPDATE raw.support_tickets SET closed_at = '2025-02-28 12:00:00+00' WHERE id = 40" to 1L),
        "support_tickets_channel_known" to ("UPDATE raw.support_tickets SET channel = 'fax' WHERE id = 40" to 1L),
        "support_tickets_priority_known" to ("UPDATE raw.support_tickets SET priority = NULL WHERE id = 40" to 1L),
        "contracts_end_after_start" to ("UPDATE raw.contracts SET ends_on = '2024-12-31' WHERE id = 50" to 1L),
        "price_lists_region_known" to ("UPDATE raw.price_lists SET region = 'east' WHERE id = 61" to 1L),
        "price_lists_one_per_product_region" to ("UPDATE raw.price_lists SET region = 'north' WHERE id = 61" to 1L),
        "products_sku_unique" to ("INSERT INTO raw.products (id, sku) VALUES (2, 'SKU-1')" to 1L),
        // a stand-in catalogue with one list price twice: the rule checks what catalogue_current gives,
        // however catalogue_current is computed
        "catalogue_one_list_price_per_region" to (
            "CREATE OR REPLACE VIEW marts.catalogue_current AS SELECT * FROM (VALUES " +
                "(DATE '2025-03-04', 1, 'north', CAST(NULL AS BIGINT), 10.00), (DATE '2025-03-04', 1, 'north', NULL, 12.00)) " +
                "t(business_date, product_id, region, account_id, price)" to 1L
            ),
        "ar_aging_matches_detail" to ("CREATE OR REPLACE VIEW marts.invoice_aging_detail AS SELECT * FROM marts.invoice_aging_detail_built WHERE invoice_id <> 2" to 1L),
        "hist_ops_known" to ("INSERT INTO hist.payments_changes (_cdc_lsn, _cdc_seq, _cdc_op, id) VALUES (101, 0, 'x', 20)" to 1L),
    )

    @Test
    fun `each rule added with the finance, support, legal and catalogue marts catches its row`() {
        breaks.keys shouldContainAll RuleCatalog.all().filter { it.owner != null }.map { it.name }
        for ((rule, case) in breaks) {
            wh.close()
            wh = fresh()
            cleanLedger()
            withClue("$rule on the clean ledger") { violations(rule) shouldBe 0L }
            if (rule == "ar_aging_matches_detail") {
                // the detail mart is swapped for a copy that drops one open invoice
                wh.execute("ALTER VIEW marts.invoice_aging_detail RENAME TO invoice_aging_detail_built")
            }
            wh.execute(case.first)
            withClue(rule) { violations(rule) shouldBe case.second }
        }
    }
}
