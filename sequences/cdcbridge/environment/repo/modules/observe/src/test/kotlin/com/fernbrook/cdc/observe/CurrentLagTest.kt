package com.fernbrook.cdc.observe

import com.fernbrook.cdc.observe.ObserveFixtures.SLOT
import com.fernbrook.cdc.observe.ObserveFixtures.slot
import com.fernbrook.cdc.observe.ObserveFixtures.view
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class CurrentLagTest {
    private val view = view(
        0x3400000L,
        slots = listOf(
            slot("search_indexer", confirmed = null),
            slot(SLOT, confirmed = 0x33FF000L, active = true),
            slot("rh_spring", confirmed = 0x1400000L),
        ),
    )

    @Test
    fun `the text is the lines lag has always printed, slots by name`() {
        CurrentLag.text(view) shouldBe """
            source at 0/3400000
            bridge_test: 4096 byte(s) behind (active)
            rh_spring: 33554432 byte(s) behind
            search_indexer: no confirmed position

        """.trimIndent()
    }

    @Test
    fun `pretty sizes are pg_size_pretty's`() {
        val text = CurrentLag.text(view, pretty = true)
        text shouldContain "bridge_test: 4096 bytes behind (active)\n"
        text shouldContain "rh_spring: 32 MB behind\n"
    }

    @Test
    fun `json gives each slot's role and lag`() {
        val json = CurrentLag.json(view, SLOT)
        json shouldContain "\"source_wal\": \"0/3400000\""
        json shouldContain "{\n      \"slot\": \"bridge_test\",\n      \"role\": \"bridge\",\n      \"confirmed\": \"0/33FF000\",\n      \"lag_bytes\": 4096,\n      \"active\": true\n    }"
        json shouldContain "\"role\": \"rehearsal\""
        json shouldContain "\"lag_bytes\": null"
    }
}
