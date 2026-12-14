package com.fernbrook.cdc.observe

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.observe.ObserveFixtures.SLOT
import com.fernbrook.cdc.observe.ObserveFixtures.batch
import com.fernbrook.cdc.warehouse.FileReader
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldStartWith
import org.junit.jupiter.api.Test
import java.time.Instant

class LagHistoryTest {
    /** Two busy days with a quiet one between, and one batch of a rehearsal slot. */
    private fun warehouse(): Warehouse = ObserveFixtures.warehouse().also { wh ->
        batch(wh, 1, 0x2000000L, 0x2004000L, 50, 300, "2025-03-02 06:00:01+00")
        batch(wh, 2, 0x2004000L, 0x2009000L, 50, 280, "2025-03-02 06:00:03+00")
        batch(wh, 3, 0x2009000L, 0x200A000L, 4, 9, "2025-03-02 18:30:00+00")
        batch(wh, 4, 0x200A000L, 0x2108000L, 50, 410, "2025-03-04 06:00:02+00")
        batch(wh, 5, 0x2108000L, 0x2108800L, 2, 2, "2025-03-04 06:45:10+00")
        batch(wh, 6, 0x2108800L, 0x2109000L, 1, 1, "2025-03-04 07:05:00+00")
        batch(wh, 7, 0x5000000L, 0x5001000L, 1, 1, "2025-03-04 07:06:00+00", slot = "rh_spring")
    }

    private fun history(wh: Warehouse, slot: String = SLOT) = LagHistory(FileReader(wh), slot)

    @Test
    fun `the daily summary covers the last days up to the newest batch, quiet days included`() {
        warehouse().use { wh ->
            val rows = history(wh).summary(Period.DAY, 3)
            rows.map { Period.DAY.format(it.bucket) } shouldBe listOf("2025-03-02", "2025-03-03", "2025-03-04")
            rows.map { it.batches } shouldBe listOf(3L, 0L, 3L)
            rows.map { it.txns } shouldBe listOf(104L, 0L, 53L)
            rows.map { it.changes } shouldBe listOf(589L, 0L, 413L)
            rows[0].through shouldBe Lsn(0x200A000L)
            rows[1].through shouldBe null
            rows[2].through shouldBe Lsn(0x2109000L)
            LagHistory.time(rows[2].firstAppliedEpoch) shouldBe "2025-03-04 06:00:02"
            LagHistory.time(rows[2].lastAppliedEpoch) shouldBe "2025-03-04 07:05:00"
        }
    }

    @Test
    fun `hourly periods are UTC hours`() {
        warehouse().use { wh ->
            val rows = history(wh).summary(Period.HOUR, 2)
            rows.map { Period.HOUR.format(it.bucket) } shouldBe listOf("2025-03-04 06:00", "2025-03-04 07:00")
            rows.map { it.batches } shouldBe listOf(2L, 1L)
        }
    }

    @Test
    fun `each slot has its own history`() {
        warehouse().use { wh ->
            val rows = history(wh, "rh_spring").summary(Period.DAY, 1)
            rows.single().batches shouldBe 1L
            history(wh, "nobody").summary(Period.DAY, 7).shouldBeEmpty()
        }
    }

    @Test
    fun `batches are listed in batch order from a time or a batch, a page at a time`() {
        warehouse().use { wh ->
            val h = history(wh)
            val fromTime = h.batches(LagHistory.Start(since = LagHistory.parseTime("2025-03-02T12:00")), limit = 2)
            fromTime.batches.map { it.batchId } shouldBe listOf(3L, 4L)
            fromTime.next shouldBe 5L
            val rest = h.batches(LagHistory.Start(fromBatch = fromTime.next), limit = 2)
            rest.batches.map { it.batchId } shouldBe listOf(5L, 6L)
            rest.next shouldBe null
            val window = h.batches(LagHistory.Start(since = LagHistory.parseTime("2025-03-02")), until = LagHistory.parseTime("2025-03-03"))
            window.batches.map { it.batchId } shouldBe listOf(1L, 2L, 3L)
            window.batches[1].after shouldBe Lsn(0x2004000L)
            window.batches[1].through shouldBe Lsn(0x2009000L)
            window.batches[1].walBytes shouldBe 0x5000L
        }
    }

    @Test
    fun `a page needs exactly one start`() {
        shouldThrow<IllegalArgumentException> { LagHistory.Start() }
        shouldThrow<IllegalArgumentException> { LagHistory.Start(Instant.EPOCH, 1) }
    }

    @Test
    fun `times on the command line are UTC unless they carry an offset`() {
        LagHistory.parseTime("2025-03-04") shouldBe Instant.parse("2025-03-04T00:00:00Z")
        LagHistory.parseTime("2025-03-04T10:15") shouldBe Instant.parse("2025-03-04T10:15:00Z")
        LagHistory.parseTime("2025-03-04 10:15:30") shouldBe Instant.parse("2025-03-04T10:15:30Z")
        LagHistory.parseTime("2025-03-04T10:15:30+01:00") shouldBe Instant.parse("2025-03-04T09:15:30Z")
        LagHistory.parseTime("2025-03-04T10:15:30Z") shouldBe Instant.parse("2025-03-04T10:15:30Z")
        shouldThrow<IllegalArgumentException> { LagHistory.parseTime("yesterday") }.message shouldContain "not a date"
    }

    @Test
    fun `the summary text is a table with totals and the way to the batches`() {
        warehouse().use { wh ->
            val text = LagHistoryText.summary(SLOT, Period.DAY, history(wh).summary(Period.DAY, 3))
            text shouldStartWith "batches applied for slot bridge_test, per day (UTC; times are the bridge's clock)\n"
            text shouldContain "  day         batches  txns  changes  first     last      through\n"
            text shouldContain "  2025-03-02  3        104   589      06:00:01  18:30:00  0/200A000\n"
            text shouldContain "  2025-03-03  0        0     0        -         -         -\n"
            text shouldContain "3 day(s): 6 batch(es), 157 transaction(s), 1002 change(s)\n"
            text shouldContain "`cdcctl lag --history --batches --since TIME`"
            LagHistoryText.summary(SLOT, Period.DAY, emptyList()) shouldBe "no batches applied for slot bridge_test\n"
        }
    }

    @Test
    fun `the batches text shows each batch's positions and size`() {
        warehouse().use { wh ->
            val page = history(wh).batches(LagHistory.Start(fromBatch = 4), limit = 2)
            val text = LagHistoryText.batches(SLOT, page)
            val lines = text.lines()
            lines[0].trim().split(Regex("\\s+")) shouldBe listOf("batch", "applied", "(UTC)", "after", "through", "wal", "txns", "changes")
            lines[1].trim().split(Regex("\\s+")) shouldBe listOf("4", "2025-03-04", "06:00:02", "0/200A000", "0/2108000", "1016", "kB", "50", "410")
            lines[2].trim().split(Regex("\\s+")) shouldBe listOf("5", "2025-03-04", "06:45:10", "0/2108000", "0/2108800", "2048", "bytes", "2", "2")
            text shouldContain "2 batch(es); more from `--from-batch 6`\n"
        }
    }

    @Test
    fun `json carries the same rows`() {
        warehouse().use { wh ->
            val h = history(wh)
            val summary = LagHistoryText.summaryJson(SLOT, Period.DAY, h.summary(Period.DAY, 1))
            summary shouldContain "\"period\": \"day\""
            summary shouldContain "\"start\": \"2025-03-04\""
            summary shouldContain "\"through\": \"0/2109000\""
            val batches = LagHistoryText.batchesJson(SLOT, h.batches(LagHistory.Start(fromBatch = 6)))
            batches shouldContain "\"batch\": 6"
            batches shouldContain "\"applied_at\": \"2025-03-04 07:05:00\""
            batches shouldContain "\"wal_bytes\": 2048"
            batches shouldContain "\"next_batch\": null"
        }
    }
}
