package com.fernbrook.cdc.observe

import com.fernbrook.cdc.observe.ObserveFixtures.SLOT
import com.fernbrook.cdc.observe.ObserveFixtures.batch
import com.fernbrook.cdc.observe.ObserveFixtures.checkpoint
import com.fernbrook.cdc.observe.ObserveFixtures.epoch
import com.fernbrook.cdc.observe.ObserveFixtures.slot
import com.fernbrook.cdc.observe.ObserveFixtures.view
import com.fernbrook.cdc.source.WalStatus
import com.fernbrook.cdc.warehouse.FileReader
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class MetricsCollectorTest {
    private fun collect(
        wh: Warehouse,
        source: SourceProbe = ObserveFixtures.probe(view(0x3400000L, slots = listOf(slot(SLOT, active = true)))),
        drift: (() -> List<SchemaDrift>)? = null,
    ): Map<String, MetricFamily> =
        MetricsCollector(FileReader(wh), source, ObserveFixtures.policy(), SLOT, ObserveFixtures.PUBLICATION, { false }, drift)
            .collect().associateBy { it.name }

    @Test
    fun `every slot gets its position, lag, retention, activity and wal status`() {
        ObserveFixtures.warehouse().use { wh ->
            val source = ObserveFixtures.probe(
                view(
                    0x3400000L, "7100000000000000001",
                    listOf(
                        slot(SLOT, confirmed = 0x3380000L, restart = 0x3300000L, active = true),
                        slot("rh_spring", confirmed = 0x2000000L, restart = 0x1F00000L, status = WalStatus.EXTENDED, safe = 5_000_000),
                        slot("search_indexer", confirmed = null, restart = null, status = WalStatus.LOST),
                    ),
                ),
            )
            val m = collect(wh, source)
            m.getValue("cdc_source_wal_lsn").samples.single().value shouldBe 0x3400000L.toDouble()
            m.getValue("cdc_slot_lag_bytes").value("slot" to SLOT, "role" to "bridge") shouldBe 0x80000.toDouble()
            m.getValue("cdc_slot_lag_bytes").value("slot" to "rh_spring", "role" to "rehearsal") shouldBe 0x1400000.toDouble()
            m.getValue("cdc_slot_lag_bytes").value("slot" to "search_indexer", "role" to "other") shouldBe null
            m.getValue("cdc_slot_retained_bytes").value("slot" to "rh_spring", "role" to "rehearsal") shouldBe 0x1500000.toDouble()
            m.getValue("cdc_slot_active").value("slot" to SLOT, "role" to "bridge") shouldBe 1.0
            m.getValue("cdc_slot_active").value("slot" to "search_indexer", "role" to "other") shouldBe 0.0
            m.getValue("cdc_slot_wal_status").value("slot" to "search_indexer", "status" to "lost") shouldBe 1.0
            m.getValue("cdc_slot_wal_status").value("slot" to "rh_spring", "status" to "extended") shouldBe 1.0
            m.getValue("cdc_slot_safe_wal_bytes").samples.map { it.labels.single() } shouldBe listOf("rh_spring")
        }
    }

    @Test
    fun `checkpoints are exported, and a slot behind its warehouse reads as a restored source`() {
        ObserveFixtures.warehouse().use { wh ->
            checkpoint(wh, committed = 0x3390000L, confirmed = 0x3390000L)
            val ahead = collect(wh, ObserveFixtures.probe(view(0x3400000L, slots = listOf(slot(SLOT, confirmed = 0x3390000L)))))
            ahead.getValue("cdc_checkpoint_committed_lsn").value("slot" to SLOT) shouldBe 0x3390000L.toDouble()
            ahead.getValue("cdc_checkpoint_updated_timestamp_seconds").value("slot" to SLOT) shouldBe epoch("2025-03-04T10:00:00Z")
            ahead.getValue("cdc_source_restored").samples.single().value shouldBe 0.0

            val behind = collect(wh, ObserveFixtures.probe(view(0x3400000L, slots = listOf(slot(SLOT, confirmed = 0x3200000L)))))
            behind.getValue("cdc_source_restored").samples.single().value shouldBe 1.0
        }
    }

    @Test
    fun `batch totals are per slot, with the newest batch's id, end and time`() {
        ObserveFixtures.warehouse().use { wh ->
            batch(wh, 1, 0x3000000L, 0x3010000L, 50, 410, "2025-03-04 09:00:00+00")
            batch(wh, 2, 0x3010000L, 0x3018000L, 12, 37, "2025-03-04 09:00:05+00")
            batch(wh, 3, 0x3100000L, 0x3108000L, 3, 3, "2025-03-04 09:30:00+00", slot = "rh_spring")
            val m = collect(wh)
            m.getValue("cdc_batches_applied_total").value("slot" to SLOT) shouldBe 2.0
            m.getValue("cdc_transactions_applied_total").value("slot" to SLOT) shouldBe 62.0
            m.getValue("cdc_changes_applied_total").value("slot" to SLOT) shouldBe 447.0
            m.getValue("cdc_last_batch_id").value("slot" to SLOT) shouldBe 2.0
            m.getValue("cdc_last_batch_through_lsn").value("slot" to SLOT) shouldBe 0x3018000L.toDouble()
            m.getValue("cdc_last_batch_applied_timestamp_seconds").value("slot" to SLOT) shouldBe epoch("2025-03-04T09:00:05Z")
            m.getValue("cdc_batches_applied_total").value("slot" to "rh_spring") shouldBe 1.0
        }
    }

    @Test
    fun `tables report rows, received changes and last sync, and a table not in the warehouse has none`() {
        ObserveFixtures.warehouse().use { wh ->
            ObserveFixtures.widget(wh, 1, 100, "2025-03-04 09:00:00+00")
            ObserveFixtures.widget(wh, 2, 200, "2025-03-04 09:10:00+00")
            wh.execute("INSERT INTO hist.widgets_changes VALUES (1, 'widget one', 300, 0, 'U', NULL, NULL)")
            val m = collect(wh)
            val rows = m.getValue("cdc_table_rows")
            rows.value("table" to "widgets") shouldBe 2.0
            rows.value("table" to "labels") shouldBe 0.0
            rows.value("table" to "parts") shouldBe null
            m.getValue("cdc_table_changes_total").value("table" to "widgets") shouldBe 3.0
            m.getValue("cdc_table_changes_total").value("table" to "labels") shouldBe null
            m.getValue("cdc_table_last_synced_timestamp_seconds").value("table" to "widgets") shouldBe epoch("2025-03-04T09:10:00Z")
            m.getValue("cdc_table_last_synced_timestamp_seconds").value("table" to "labels") shouldBe null
        }
    }

    @Test
    fun `skipped relations are counted per slot`() {
        ObserveFixtures.warehouse().use { wh ->
            wh.execute("INSERT INTO meta.skipped_relations VALUES (?, 'app.sessions', 10, 90, 14)", SLOT)
            collect(wh).getValue("cdc_skipped_changes_total").value("slot" to SLOT, "relation" to "app.sessions") shouldBe 14.0
        }
    }

    @Test
    fun `schema drift is exported only when the caller supplies it, as column counts`() {
        ObserveFixtures.warehouse().use { wh ->
            collect(wh).containsKey("cdc_schema_drift_columns") shouldBe false
            val drift = listOf(SchemaDrift("widgets", listOf("colour", "weight"), emptyList()), SchemaDrift("labels", emptyList(), listOf("legacy")))
            val f = collect(wh, drift = { drift }).getValue("cdc_schema_drift_columns")
            f.value("table" to "widgets", "side" to "source_only") shouldBe 2.0
            f.value("table" to "labels", "side" to "warehouse_only") shouldBe 1.0
            f.samples.size shouldBe 2
            ExpositionWriter.write(listOf(f)).contains("colour") shouldBe false
        }
    }

    @Test
    fun `a source that does not answer leaves the warehouse's figures and says so`() {
        ObserveFixtures.warehouse().use { wh ->
            batch(wh, 1, 0x3000000L, 0x3010000L, 5, 9, "2025-03-04 09:00:00+00")
            val collector = MetricsCollector(FileReader(wh), ObserveFixtures.unreachable, ObserveFixtures.policy(), SLOT, ObserveFixtures.PUBLICATION, { true })
            val m = collector.collect().associateBy { it.name }
            m.getValue("cdc_scrape_error").value("part" to "source") shouldBe 1.0
            m.getValue("cdc_slot_lag_bytes").samples.shouldBeEmpty()
            m.getValue("cdc_source_restored").samples.shouldBeEmpty()
            m.getValue("cdc_batches_applied_total").value("slot" to SLOT) shouldBe 1.0
            m.getValue("cdc_bridge_up").samples.single().value shouldBe 1.0
            collector.lastErrors.single().message shouldBe "Connection to 127.0.0.1:1 refused."
        }
    }

    @Test
    fun `the info family carries the production id and configuration`() {
        ObserveFixtures.warehouse().use { wh ->
            ObserveFixtures.production(wh, "7100000000000000001")
            collect(wh).getValue("cdc_info").value("production" to "7100000000000000001", "slot" to SLOT, "publication" to "pub_test") shouldBe 1.0
        }
    }

    @Test
    fun `two scrapes of the same state are the same page, apart from the scrape's own duration`() {
        ObserveFixtures.warehouse().use { wh ->
            ObserveFixtures.widget(wh, 1, 100, "2025-03-04 09:00:00+00")
            batch(wh, 1, 0x3000000L, 0x3010000L, 5, 9, "2025-03-04 09:00:00+00")
            fun page() = ExpositionWriter.write(collect(wh).values.filter { it.name != "cdc_scrape_duration_seconds" })
            val first = page()
            page() shouldBe first
            first shouldContain "# TYPE cdc_batches_applied_total counter"
            ExpositionParser.parse(first).map { it.name }.sorted() shouldBe collect(wh).keys.filter { it != "cdc_scrape_duration_seconds" }.sorted()
        }
    }
}
