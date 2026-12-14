package com.fernbrook.cdc.marts

import com.fernbrook.cdc.marts.MartFixture.Companion.row
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/**
 * The catalogue marts. category_mix is tested on a stub of catalogue_current: the test is about
 * the review on top of the catalogue, not about the catalogue. price_changes reads price_history,
 * fed here through the dump's daily copies.
 */
class CatalogueMartsTest {
    private val fx = MartFixture()

    @AfterEach
    fun close() = fx.close()

    private val catalogueColumns = listOf(
        "business_date DATE", "product_id BIGINT", "sku VARCHAR", "name VARCHAR", "category VARCHAR",
        "region VARCHAR", "account_id BIGINT", "price DECIMAL(12,2)", "price_source VARCHAR",
    )

    @Test
    fun `category mix spreads list prices and counts account prices per category and region`() {
        fx.stub(
            "marts.catalogue_current", catalogueColumns,
            listOf("2025-03-04", 1, "SKU-1", "A4 paper", "paper", "north", null, "10.00", "list"),
            listOf("2025-03-04", 2, "SKU-2", "A3 paper", "paper", "north", null, "20.00", "list"),
            listOf("2025-03-04", 3, "SKU-3", "Card", "paper", "north", null, "40.00", "list"),
            listOf("2025-03-04", 1, "SKU-1", "A4 paper", "paper", "north", 500, "9.00", "account"),
            listOf("2025-03-04", 2, "SKU-2", "A3 paper", "paper", "north", 501, "18.00", "account"),
            listOf("2025-03-04", 3, "SKU-3", "Card", "paper", "north", 501, "36.00", "account"),
            listOf("2025-03-04", 4, "SKU-4", "Toner", "ink", "south", null, "5.00", "list"),
        )
        fx.values("SELECT * FROM marts.category_mix ORDER BY category, region") shouldBe listOf(
            listOf("2025-03-04", "ink", "south", "1", "5", "5", "5", "0", "0"),
            listOf("2025-03-04", "paper", "north", "3", "10", "20", "40", "3", "2"),
        )
    }

    @Test
    fun `category mix of an empty catalogue is empty`() {
        fx.stub("marts.catalogue_current", catalogueColumns)
        fx.one("SELECT count(*) FROM marts.category_mix") shouldBe "0"
    }

    private fun day(date: String, product: Long, region: String, price: String, account: Long? = null) = row(
        "business_date" to date, "product_id" to product, "region" to region, "account_id" to account,
        "price" to price, "price_source" to if (account == null) "list" else "account",
    )

    @Test
    fun `price changes are the days a list price differs from its previous day present`() {
        fx.insert(
            "dump.catalogue_daily",
            day("2025-03-01", 1, "north", "10.00"),
            day("2025-03-02", 1, "north", "10.00"),
            day("2025-03-03", 1, "north", "11.00"),
            day("2025-03-06", 1, "north", "12.10"),
            day("2025-03-01", 1, "north", "9.00", account = 500),
            day("2025-03-02", 1, "north", "8.00", account = 500),
            day("2025-03-01", 2, "south", "0.00"),
            day("2025-03-02", 2, "south", "5.00"),
            day("2025-03-01", 3, "west", "7.00"),
        )
        fx.values("SELECT * FROM marts.price_changes ORDER BY product_id, region, business_date") shouldBe listOf(
            listOf("2025-03-03", "1", "north", "10", "11", "1", "10", "1"),
            listOf("2025-03-06", "1", "north", "11", "12.1", "1.1", "10", "3"),
            listOf("2025-03-02", "2", "south", "0", "5", "5", null, "1"),
        )
    }
}
