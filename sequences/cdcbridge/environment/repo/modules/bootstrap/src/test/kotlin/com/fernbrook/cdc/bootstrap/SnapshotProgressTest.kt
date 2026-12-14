package com.fernbrook.cdc.bootstrap

import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class SnapshotProgressTest {
    @Test
    fun `rate, share and time left`() {
        val p = SnapshotProgress("refunds", chunks = 4, rows = 40_000, estimate = 100_000, elapsedMs = 4_000, done = false)
        p.rate shouldBe 10_000
        p.percent shouldBe 40
        p.etaSeconds shouldBe 6
        ProgressLines.format("resync", p) shouldBe "resync refunds: 40,000 of ~100,000 rows (40%), 4 chunks, 10,000 rows/s, ~6 s left"
    }

    @Test
    fun `a low estimate never shows a full bar before the end`() {
        val p = SnapshotProgress("refunds", 9, rows = 120_000, estimate = 100_000, elapsedMs = 6_000, done = false)
        p.percent shouldBe 99
        p.etaSeconds shouldBe null
        p.copy(done = true).percent shouldBe 100
    }

    @Test
    fun `no estimate, no share`() {
        val p = SnapshotProgress("refunds", 1, rows = 500, estimate = null, elapsedMs = 0, done = true)
        p.percent shouldBe null
        p.rate shouldBe 0
        ProgressLines.format("resync", p) shouldBe "resync refunds: 500 rows, 1 chunk, done in 0.0 s"
    }

    @Test
    fun `lines are throttled but the last one always prints`() {
        var now = 0L
        val printed = ArrayList<String>()
        val lines = ProgressLines("resync", { printed += it }, intervalMs = 1_000, clock = { now })
        for (i in 1..10) {
            now = i * 300L
            lines.progress(SnapshotProgress("t", i, i * 10L, 100, now, done = i == 10))
        }
        printed.map { it.substringAfter(": ").substringBefore(" ") } shouldBe listOf("10", "50", "90", "100")
    }
}
