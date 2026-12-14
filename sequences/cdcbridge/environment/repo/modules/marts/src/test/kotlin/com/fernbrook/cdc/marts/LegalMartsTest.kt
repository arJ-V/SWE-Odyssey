package com.fernbrook.cdc.marts

import com.fernbrook.cdc.marts.MartFixture.Companion.row
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import java.time.LocalDate
import java.time.temporal.ChronoUnit

/** The legal marts: renewals due (with the terms on file) and the desk's daily activity. */
class LegalMartsTest {
    private val fx = MartFixture()

    @AfterEach
    fun close() = fx.close()

    private fun contract(id: Long, status: String, starts: String, ends: String, terms: String?, updated: String) = row(
        "id" to id, "customer_id" to 100 + id, "title" to "Supply agreement $id", "status" to status, "terms" to terms,
        "value" to "1000.00", "starts_on" to starts, "ends_on" to ends, "updated_at" to "$updated 12:00:00+00",
    )

    private fun event(id: Long, contract: Long, at: String?) = row(
        "id" to id, "contract_id" to contract, "kind" to "note", "actor" to "desk", "at" to at?.let { "$it 12:00:00+00" },
    )

    @Test
    fun `renewals list contracts not yet ended, as of the last contract change`() {
        val clauses = "1. Supply. 2. Payment within thirty days."
        fx.insert(
            "raw.contracts",
            contract(1, "active", "2024-06-01", "2025-04-10", clauses, "2025-03-31"),
            contract(2, "active", "2024-07-01", "2025-06-29", "", "2025-03-01"),
            contract(3, "active", "2024-03-30", "2025-03-30", clauses, "2025-03-02"),
            contract(4, "draft", "2025-01-01", "2026-01-01", null, "2025-02-01"),
        )
        fx.insert("raw.contract_events", event(1, 1, "2025-03-05"), event(2, 1, "2025-03-20"), event(3, 3, "2025-03-02"))

        val term1 = ChronoUnit.DAYS.between(LocalDate.parse("2024-06-01"), LocalDate.parse("2025-04-10")).toString()
        fx.values(
            "SELECT contract_id, as_of, days_to_end, renewal_window, term_days, terms_on_file, terms_length, events " +
                "FROM marts.contract_renewals ORDER BY contract_id",
        ) shouldBe listOf(
            listOf("1", "2025-03-31", "10", "0-30", term1, "true", clauses.length.toString(), "2"),
            listOf("2", "2025-03-31", "90", "31-90", "363", "false", "0", "0"),
            listOf("4", "2025-03-31", "276", "180+", "365", "false", null, "0"),
        )
        fx.one("SELECT last_event_at = TIMESTAMPTZ '2025-03-20 12:00:00+00' FROM marts.contract_renewals WHERE contract_id = 1") shouldBe "true"
    }

    @Test
    fun `a contract ending on the as-of day is still due`() {
        fx.insert("raw.contracts", contract(1, "active", "2024-03-31", "2025-03-31", "terms", "2025-03-31"))
        fx.values("SELECT days_to_end, renewal_window FROM marts.contract_renewals") shouldBe listOf(listOf("0", "0-30"))
    }

    @Test
    fun `the desk's activity counts events, contracts and contracts new that day`() {
        fx.insert(
            "raw.contract_events",
            event(1, 1, "2025-03-05"),
            event(2, 1, "2025-03-06"),
            event(3, 2, "2025-03-06"),
            event(4, 2, "2025-03-06"),
            event(5, 3, null),
        )
        fx.values("SELECT * FROM marts.contract_events_daily ORDER BY day") shouldBe listOf(
            listOf("2025-03-05", "1", "1", "1"),
            listOf("2025-03-06", "3", "2", "1"),
        )
    }
}
