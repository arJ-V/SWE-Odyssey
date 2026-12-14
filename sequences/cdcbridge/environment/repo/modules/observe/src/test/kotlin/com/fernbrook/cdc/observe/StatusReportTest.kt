package com.fernbrook.cdc.observe

import com.fernbrook.cdc.observe.ObserveFixtures.SLOT
import com.fernbrook.cdc.observe.ObserveFixtures.checkpoint
import com.fernbrook.cdc.observe.ObserveFixtures.slot
import com.fernbrook.cdc.observe.ObserveFixtures.view
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldStartWith
import org.junit.jupiter.api.Test

class StatusReportTest {
    private val drift = listOf(SchemaDrift("widgets", listOf("colour"), emptyList()), SchemaDrift("labels", emptyList(), listOf("legacy")))

    @Test
    fun `the report holds what the text status prints`() {
        ObserveFixtures.warehouse().use { wh ->
            ObserveFixtures.production(wh, "7100000000000000001")
            checkpoint(wh, committed = 0x3380000L, confirmed = 0x3380000L)
            ObserveFixtures.widget(wh, 1, 100, "2025-03-04 09:00:00+00")
            wh.execute("INSERT INTO meta.skipped_relations VALUES (?, 'app.sessions', 10, 90, 14)", SLOT)
            val source = ObserveFixtures.probe(view(0x3400000L, "7100000000000000001", listOf(slot(SLOT, confirmed = 0x3380000L, active = false))))
            val r = StatusReport.collect(source, wh, ObserveFixtures.policy(), SLOT) { drift }
            r.wrongWarehouse shouldBe false
            r.sourceRestored shouldBe false
            r.lagBytes shouldBe 0x80000L
            r.tables shouldBe mapOf("labels" to 0L, "parts" to null, "widgets" to 1L)
            r.skipped shouldBe listOf("app.sessions" to 14)
            r.drift shouldBe drift
            r.errors shouldBe emptyList()
        }
    }

    @Test
    fun `the json lists drift exactly as given, and keeps a fixed key order`() {
        ObserveFixtures.warehouse().use { wh ->
            val source = ObserveFixtures.probe(view(0x3400000L, slots = listOf(slot(SLOT))))
            val json = StatusReport.collect(source, wh, ObserveFixtures.policy(), SLOT) { drift }.json(mapOf("last_stop" to null))
            json shouldStartWith "{\n  \"bridge\": \"stopped\",\n  \"production\": null,"
            json shouldContain """
                |  "schema_drift": [
                |    {
                |      "table": "widgets",
                |      "source_only": ["colour"],
                |      "warehouse_only": []
                |    },
                |    {
                |      "table": "labels",
                |      "source_only": [],
                |      "warehouse_only": ["legacy"]
                |    }
                |  ],
            """.trimMargin()
            val keys = Regex("^  \"([a-z_]+)\":", RegexOption.MULTILINE).findAll(json).map { it.groupValues[1] }.toList()
            keys shouldBe listOf(
                "bridge", "production", "source_system_identifier", "wrong_warehouse", "slot", "warehouse", "source_restored",
                "lag_bytes", "tables", "skipped_relations", "schema_drift", "errors", "last_stop",
            )
        }
    }

    @Test
    fun `a slot behind the warehouse's confirmed position is a restored source, another cluster a wrong warehouse`() {
        ObserveFixtures.warehouse().use { wh ->
            ObserveFixtures.production(wh, "7100000000000000001")
            checkpoint(wh, committed = 0x3380000L, confirmed = 0x3380000L)
            val source = ObserveFixtures.probe(view(0x3400000L, "7100000000000000002", listOf(slot(SLOT, confirmed = 0x3000000L))))
            val r = StatusReport.collect(source, wh, ObserveFixtures.policy(), SLOT) { emptyList() }
            r.sourceRestored shouldBe true
            r.wrongWarehouse shouldBe true
            r.json() shouldContain "\"warehouse\": {\n    \"committed\": \"0/3380000\",\n    \"confirmed\": \"0/3380000\"\n  },"
        }
    }

    @Test
    fun `a missing slot is reported as missing`() {
        ObserveFixtures.warehouse().use { wh ->
            val r = StatusReport.collect(ObserveFixtures.probe(view(slots = listOf(slot("rh_spring")))), wh, ObserveFixtures.policy(), SLOT) { emptyList() }
            r.json() shouldContain "\"slot\": {\n    \"name\": \"bridge_test\",\n    \"missing\": true\n  },"
        }
    }

    @Test
    fun `without the source the warehouse's side is still given, and drift is not guessed`() {
        ObserveFixtures.warehouse().use { wh ->
            checkpoint(wh, committed = 0x3380000L, confirmed = 0x3380000L)
            var asked = false
            val r = StatusReport.collect(ObserveFixtures.unreachable, wh, ObserveFixtures.policy(), SLOT) { asked = true; drift }
            asked shouldBe false
            r.drift shouldBe null
            r.checkpoint?.committed?.toString() shouldBe "0/3380000"
            val json = r.json()
            json shouldContain "\"slot\": null,"
            json shouldContain "\"schema_drift\": null,"
            json shouldContain "\"part\": \"source\""
        }
    }

    @Test
    fun `while the bridge runs the json says so, as the text does`() {
        StatusReport.running("4242") shouldBe "{\n  \"bridge\": \"running\",\n  \"pid\": 4242\n}\n"
    }
}
