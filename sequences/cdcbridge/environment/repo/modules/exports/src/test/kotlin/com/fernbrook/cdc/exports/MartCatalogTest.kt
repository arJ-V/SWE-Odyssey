package com.fernbrook.cdc.exports

import com.fernbrook.cdc.marts.MartBuilder
import com.fernbrook.cdc.marts.MartGraph
import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainAll
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test
import java.nio.file.Files

/**
 * The catalog's mart entries against the marts as built (ADR 0001): what readers look up in
 * docs/warehouse/catalog.yaml is what an export or a query of the mart gives them. The gate checks
 * that every mart has an entry (G5); this checks the columns of the entries that list them. An
 * entry with `columns: {}` documents the mart by its file alone and is not compared.
 *
 * It lives with the exports because they are what other teams receive, and this module sees both
 * the marts and the YAML reader. It skips in a build tree without docs/ (the image's warm build).
 */
class MartCatalogTest {
    private val wh = ScratchWarehouse.create().also { MartBuilder.build(it) }

    @AfterEach
    fun close() = wh.close()

    @Suppress("UNCHECKED_CAST")
    private fun catalog(): Map<String, Map<String, Any?>> {
        val path = TestRepo.root().resolve("docs/warehouse/catalog.yaml")
        assumeTrue(Files.isRegularFile(path), "the image's warm build copies only what the build reads")
        val doc = YamlDocs.parse(Files.readString(path)) as Map<String, Any?>
        return (doc["tables"] as Map<String, Any?>).mapValues { (_, v) -> v as? Map<String, Any?> ?: emptyMap() }
    }

    private fun viewColumns(mart: String): List<String> = wh.columns("marts", mart).keys.toList()

    @Test
    fun `documented mart columns are the columns the mart has, in order`() {
        val cat = catalog()
        val problems = MartGraph.load().nodes.mapNotNull { n ->
            @Suppress("UNCHECKED_CAST")
            val documented = (cat["marts.${n.name}"]?.get("columns") as? Map<String, Any?>)?.keys?.toList()
            val actual = viewColumns(n.name)
            when {
                documented == null || documented.isEmpty() -> null
                documented != actual -> "marts.${n.name}: catalog lists ${documented.joinToString()}, the view has ${actual.joinToString()}"
                else -> null
            }
        }
        problems.shouldBeEmpty()
    }

    @Test
    fun `the marts added for the reading teams document every column, with an owner`() {
        val cat = catalog()
        val added = listOf(
            "cash_flow_daily", "invoice_aging_detail", "payment_failures", "vat_return", "customer_lifetime",
            "ticket_backlog", "first_response", "channel_mix", "contract_renewals", "contract_events_daily",
            "category_mix", "price_changes", "table_freshness", "apply_throughput",
        )
        MartGraph.load().nodes.map { it.name } shouldContainAll added
        val undocumented = added.filter { name ->
            val entry = cat["marts.$name"] ?: return@filter true
            val cols = entry["columns"] as? Map<*, *>
            entry["owner"] !in ExportContracts.OWNERS || cols.isNullOrEmpty() ||
                cols.values.any { (it as? String).isNullOrBlank() } ||
                (entry["description"] as? String)?.contains("modules/marts/src/main/resources/marts/$name.sql") != true
        }
        undocumented.shouldBeEmpty()
    }
}
