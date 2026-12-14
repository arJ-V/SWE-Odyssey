package com.fernbrook.cdc.marts

import com.fernbrook.cdc.marts.MartFixture.Companion.row
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

/**
 * The support marts. ticket_backlog and channel_mix read the contact report
 * (marts.support_contacts), so these tests feed them through raw.support_tickets and the real
 * report: they hold whatever columns the report gains, as long as it keeps one row per ticket
 * with its channel, day, status, priority and masked contacts. The hashes here are stand-ins;
 * equal strings play equal hashes (ADR 0005).
 */
class SupportMartsTest {
    private val fx = MartFixture()

    @AfterEach
    fun close() = fx.close()

    private fun ticket(id: Long, channel: String, priority: String?, status: String, opened: String,
                       email: String? = null, phone: String? = null, closed: String? = null) = row(
        "id" to id, "channel" to channel, "priority" to priority, "status" to status,
        "opened_at" to (if (opened.length == 10) "$opened 12:00:00+00" else opened),
        "closed_at" to closed, "requester_email" to email, "requester_phone" to phone,
    )

    @Test
    fun `the backlog buckets open tickets by age from the last day a ticket was opened`() {
        fx.insert(
            "raw.support_tickets",
            ticket(1, "email", "high", "open", "2025-03-10", email = "e1"),
            ticket(2, "email", "high", "open", "2025-03-01", email = "e1"),
            ticket(3, "phone", "normal", "in_progress", "2025-03-09", phone = "p1"),
            ticket(4, "phone", "normal", "closed", "2025-03-10", phone = "p2"),
            ticket(5, "web", "low", "open", "2025-01-01"),
        )
        fx.values("SELECT * FROM marts.ticket_backlog ORDER BY channel, priority, age") shouldBe listOf(
            listOf("email", "high", "0-1", "1", "2025-03-10", "0", "1", "1"),
            listOf("email", "high", "8-30", "1", "2025-03-01", "9", "1", "1"),
            listOf("phone", "normal", "0-1", "1", "2025-03-09", "1", "1", "0"),
            listOf("web", "low", "31+", "1", "2025-01-01", "68", "0", "0"),
        )
    }

    @Test
    fun `a requester is the email hash when there is one, else the phone hash`() {
        fx.insert(
            "raw.support_tickets",
            ticket(1, "phone", "normal", "open", "2025-03-10", email = "e1", phone = "p1"),
            ticket(2, "phone", "normal", "open", "2025-03-10", phone = "p1"),
            ticket(3, "phone", "normal", "open", "2025-03-10", email = "e1"),
        )
        // tickets 1 and 3 share e1; ticket 2 is p1 alone (ticket 1 counts as e1, not p1)
        fx.values("SELECT tickets, requesters, chasing FROM marts.ticket_backlog") shouldBe listOf(listOf("3", "2", "2"))
    }

    @Test
    fun `first response is the first move out of open in history, else the close time`() {
        fx.insert(
            "raw.support_tickets",
            ticket(1, "email", "high", "closed", "2025-03-10 09:00:00+00", closed = "2025-03-10 15:00:00+00"),
            ticket(2, "web", "low", "closed", "2025-03-10 09:00:00+00", closed = "2025-03-14 09:00:00+00"),
            ticket(3, "phone", "normal", "open", "2025-03-10 09:00:00+00"),
            ticket(4, "phone", "urgent", "in_progress", "2025-03-10 09:00:00+00"),
        )
        fx.insert(
            "hist.support_tickets_changes",
            fx.change(1, "i", "id" to 1, "status" to "open", "updated_at" to "2025-03-10 09:00:00+00"),
            fx.change(2, "u", "id" to 1, "status" to "in_progress", "updated_at" to "2025-03-10 11:00:00+00"),
            fx.change(3, "u", "id" to 1, "status" to "closed", "updated_at" to "2025-03-10 15:00:00+00"),
            fx.change(4, "i", "id" to 3, "status" to "open", "updated_at" to "2025-03-10 09:00:00+00"),
            // a snapshot read is not a response, whatever its status
            fx.change(5, "r", "id" to 4, "status" to "in_progress", "updated_at" to "2025-03-10 09:30:00+00"),
            fx.change(6, "u", "id" to 4, "status" to "in_progress", "updated_at" to "2025-03-11 08:00:00+00"),
        )
        fx.values(
            "SELECT ticket_id, response_source, minutes_to_response, target_hours, within_target " +
                "FROM marts.first_response ORDER BY ticket_id",
        ) shouldBe listOf(
            listOf("1", "history", "120", "4", "true"),
            listOf("2", "closed", "5760", "72", "false"),
            listOf("3", null, null, "24", null),
            listOf("4", "history", "1380", "24", "true"),
        )
    }

    @Test
    fun `channel mix gives each channel's share and the repeat contacts within 30 days`() {
        fx.insert(
            "raw.support_tickets",
            ticket(1, "email", "normal", "closed", "2025-03-02", email = "e1"),
            ticket(2, "phone", "high", "open", "2025-03-20", phone = "p1"),
            ticket(3, "web", "normal", "open", "2025-03-25", email = "e1"),
            ticket(4, "phone", "normal", "closed", "2025-04-10", phone = "p1"),
            ticket(5, "phone", "normal", "closed", "2025-04-28", phone = "p9"),
            ticket(6, "email", "high", "closed", "2025-04-30", email = "e1"),
            ticket(7, "phone", "low", "open", "2025-04-11"),
        )
        fx.values("SELECT * FROM marts.channel_mix ORDER BY month, channel") shouldBe listOf(
            listOf("2025-03-01", "email", "1", "0.3333", "0", "1", "1", "0", "0"),
            listOf("2025-03-01", "phone", "1", "0.3333", "1", "0", "1", "0", "0"),
            listOf("2025-03-01", "web", "1", "0.3333", "0", "0", "1", "1", "1"),
            listOf("2025-04-01", "email", "1", "0.25", "1", "1", "1", "0", "0"),
            listOf("2025-04-01", "phone", "3", "0.75", "0", "2", "2", "1", "0.3333"),
        )
    }

    @Test
    fun `of two tickets from one requester on one day only the later one is a repeat`() {
        fx.insert(
            "raw.support_tickets",
            ticket(1, "phone", "normal", "open", "2025-03-02", phone = "p1"),
            ticket(2, "phone", "normal", "open", "2025-03-02", phone = "p1"),
        )
        fx.values("SELECT tickets, requesters, repeat_contacts FROM marts.channel_mix") shouldBe listOf(listOf("2", "1", "1"))
    }
}
