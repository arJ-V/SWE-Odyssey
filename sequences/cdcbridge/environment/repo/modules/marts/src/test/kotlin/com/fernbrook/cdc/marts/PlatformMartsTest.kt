package com.fernbrook.cdc.marts

import com.fernbrook.cdc.marts.MartFixture.Companion.row
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/** The data platform's marts: freshness per raw table and the bridge's daily work from history. */
class PlatformMartsTest {
    private val fx = MartFixture()

    @AfterEach
    fun close() = fx.close()

    @Test
    fun `freshness gives rows, the last bridge write and how far each table is behind the newest`() {
        fx.insert(
            "raw.invoices",
            row("id" to 1, "updated_at" to "2025-03-04 11:00:00+00", "_cdc_synced_at" to "2025-03-04 12:00:00+00"),
            row("id" to 2, "updated_at" to "2025-03-04 12:10:00+00", "_cdc_synced_at" to "2025-03-04 12:30:00+00"),
        )
        fx.insert("raw.payments", row("id" to 1, "updated_at" to "2025-03-04 11:00:00+00", "_cdc_synced_at" to "2025-03-04 11:30:00+00"))
        fx.insert("raw.catalogue", row("product_id" to 1, "region" to "north", "price" to "1.00", "business_date" to "2025-03-03"))

        fx.values(
            "SELECT table_name, row_count, behind_newest, last_synced_at = TIMESTAMPTZ '2025-03-04 12:30:00+00', " +
                "last_business_change IS NOT NULL FROM marts.table_freshness " +
                "WHERE table_name IN ('raw.invoices', 'raw.payments', 'raw.invoice_lines', 'raw.catalogue') ORDER BY table_name",
        ) shouldBe listOf(
            listOf("raw.catalogue", "1", null, null, "true"),
            listOf("raw.invoice_lines", "0", null, null, "false"),
            listOf("raw.invoices", "2", "0", "true", "true"),
            listOf("raw.payments", "1", "60", "false", "true"),
        )
        fx.one("SELECT count(*) FROM marts.table_freshness") shouldBe "11"
    }

    @Test
    fun `throughput counts changes and transactions per write day and table, without snapshot reads`() {
        fx.insert(
            "hist.invoices_changes",
            fx.change(100, "i", "id" to 1, synced = "2025-03-04 10:00:00+00"),
            fx.change(100, "u", "id" to 2, seq = 1, synced = "2025-03-04 10:00:00+00"),
            fx.change(101, "u", "id" to 1, synced = "2025-03-04 13:00:00+00"),
            fx.change(102, "r", "id" to 3, synced = "2025-03-04 13:30:00+00"),
            fx.change(103, "i", "id" to 4, synced = "2025-03-05 10:00:00+00"),
        )
        fx.insert("hist.payments_changes", fx.change(100, "i", "id" to 9, synced = "2025-03-04 10:00:00+00"))

        fx.values(
            "SELECT day, table_name, changes, transactions, " +
                "first_write_at = TIMESTAMPTZ '2025-03-04 10:00:00+00', last_write_at = TIMESTAMPTZ '2025-03-04 13:00:00+00' " +
                "FROM marts.apply_throughput ORDER BY day, table_name",
        ) shouldBe listOf(
            listOf("2025-03-04", "invoices", "3", "2", "true", "true"),
            listOf("2025-03-04", "payments", "1", "1", "true", "false"),
            listOf("2025-03-05", "invoices", "1", "1", "false", "false"),
        )
    }
}
