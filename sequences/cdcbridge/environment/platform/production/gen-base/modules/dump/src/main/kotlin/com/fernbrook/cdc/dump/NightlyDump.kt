package com.fernbrook.cdc.dump

import com.fernbrook.cdc.core.HouseClock
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.warehouse.Warehouse
import java.sql.Timestamp
import java.time.LocalDate

data class DumpResult(val day: LocalDate, val catalogueRows: Int, val productRows: Int)

/**
 * The nightly dump (ADR 0012), from before the catalogue tables were streamed: at 02:00 it copies
 * the storefront's catalogue as the shop shows it that day into `dump.catalogue_daily` (one day
 * per run) and `raw.catalogue`, and the product master into `raw.products`. Scheduled in
 * `deploy/schedules.yaml`; `cdcctl dump run` runs it by hand.
 */
class NightlyDump(private val source: Source, private val warehouse: Warehouse) {

    fun run(day: LocalDate): DumpResult {
        val catalogue = ArrayList<List<String?>>()
        val products = ArrayList<List<String?>>()
        source.connect("cdcctl-dump").use { c ->
            c.autoCommit = false
            c.createStatement().use { it.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY") }
            c.prepareStatement("SELECT set_config('shop.business_date', ?, true)").use { it.setString(1, day.toString()); it.execute() }
            c.createStatement().use { st ->
                st.executeQuery(
                    "SELECT product_id::text, sku, name, category, region, account_id::text, price::text, price_source " +
                        "FROM app.catalogue_v ORDER BY product_id, region, account_id NULLS FIRST"
                ).use { rs -> while (rs.next()) catalogue += (1..8).map { rs.getString(it) } }
                st.executeQuery(
                    "SELECT id::text, sku, name, category, list_price::text, discontinued::text, stock_on_order::text, updated_at::text " +
                        "FROM app.products ORDER BY id"
                ).use { rs -> while (rs.next()) products += (1..8).map { rs.getString(it) } }
            }
            c.commit()
        }
        warehouse.transaction { conn ->
            warehouse.execute("DELETE FROM dump.catalogue_daily WHERE business_date = CAST(? AS DATE)", day.toString())
            // Bulk load through a staging CSV: a day is a few thousand rows.
            val staging = stage(catalogue)
            try {
                warehouse.execute(
                    "INSERT INTO dump.catalogue_daily (business_date, product_id, sku, name, category, region, account_id, price, price_source) " +
                        "SELECT CAST(? AS DATE), column0::BIGINT, column1, column2, column3, column4, column5::BIGINT, column6::DECIMAL(12,2), column7 " +
                        "FROM read_csv('${staging.toString().replace("'", "''")}', header = false, all_varchar = true, nullstr = '\\N', quote = '\"', escape = '\"')",
                    day.toString(),
                )
            } finally {
                java.nio.file.Files.deleteIfExists(staging)
            }
            warehouse.execute("DELETE FROM raw.catalogue")
            warehouse.execute(
                "INSERT INTO raw.catalogue SELECT product_id, sku, name, category, region, account_id, price, price_source, business_date " +
                    "FROM dump.catalogue_daily WHERE business_date = CAST(? AS DATE)", day.toString(),
            )
            // raw.products is refreshed in place: DuckDB refuses a key deleted and inserted again in one transaction.
            warehouse.execute("CREATE OR REPLACE TEMP TABLE products_dump (id BIGINT, sku VARCHAR, name VARCHAR, category VARCHAR, " +
                "list_price DECIMAL(12,2), discontinued BOOLEAN, stock_on_order INTEGER, updated_at TIMESTAMPTZ)")
            conn.prepareStatement(
                "INSERT INTO products_dump VALUES (CAST(? AS BIGINT), ?, ?, ?, CAST(? AS DECIMAL(12,2)), CAST(? AS BOOLEAN), " +
                    "CAST(? AS INTEGER), CAST(? AS TIMESTAMPTZ))"
            ).use { st ->
                for (r in products) {
                    for (i in 0 until 8) st.setString(i + 1, r[i])
                    st.addBatch()
                }
                st.executeBatch()
            }
            val now = Timestamp.from(HouseClock.now())
            warehouse.execute(
                "UPDATE raw.products p SET sku = d.sku, name = d.name, category = d.category, list_price = d.list_price, " +
                    "discontinued = d.discontinued, stock_on_order = d.stock_on_order, updated_at = d.updated_at, _cdc_synced_at = ? " +
                    "FROM products_dump d WHERE d.id = p.id", now,
            )
            warehouse.execute(
                "INSERT INTO raw.products (id, sku, name, category, list_price, discontinued, stock_on_order, updated_at, _cdc_synced_at) " +
                    "SELECT d.*, ? FROM products_dump d WHERE d.id NOT IN (SELECT id FROM raw.products)", now,
            )
            warehouse.execute("DELETE FROM raw.products WHERE id NOT IN (SELECT id FROM products_dump)")
            warehouse.execute("DROP TABLE products_dump")
            val n = warehouse.execute(
                "UPDATE meta.dump_runs SET ran_at = ?, catalogue_rows = ?, product_rows = ? WHERE business_date = CAST(? AS DATE)",
                now, catalogue.size, products.size, day.toString(),
            )
            if (n == 0) {
                warehouse.execute(
                    "INSERT INTO meta.dump_runs (business_date, ran_at, catalogue_rows, product_rows) VALUES (CAST(? AS DATE), ?, ?, ?)",
                    day.toString(), now, catalogue.size, products.size,
                )
            }
        }
        return DumpResult(day, catalogue.size, products.size)
    }

    private fun stage(rows: List<List<String?>>): java.nio.file.Path {
        val file = java.nio.file.Files.createTempFile("cdc-dump-", ".csv")
        java.nio.file.Files.newBufferedWriter(file).use { w ->
            for (r in rows) {
                w.write(r.joinToString(",") { v -> if (v == null) "\\N" else "\"" + v.replace("\"", "\"\"") + "\"" })
                w.newLine()
            }
        }
        return file
    }

    fun status(limit: Int = 10): List<Map<String, Any?>> =
        warehouse.rows("SELECT business_date, ran_at, catalogue_rows, product_rows FROM meta.dump_runs ORDER BY business_date DESC LIMIT $limit")
}
