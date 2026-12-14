package com.fernbrook.cdc.marts

import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainAll
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.collections.shouldNotContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

/**
 * The marts' dependency graph: the shipped index builds in order and keeps the conventions, and
 * the graph finds a relation's consumers through other marts. The synthetic graphs pin the
 * checks themselves.
 */
class MartGraphTest {
    private fun mart(name: String, body: String) = Mart(name, "CREATE OR REPLACE VIEW marts.$name AS $body;")

    @Test
    fun `the shipped marts are listed in dependency order and read no bookkeeping`() {
        MartGraph.load().problems().shouldBeEmpty()
    }

    @Test
    fun `the graph sees what the new marts are built on`() {
        val g = MartGraph.load()
        g.node("ticket_backlog")!!.martInputs shouldContainExactly listOf("support_contacts")
        g.node("channel_mix")!!.martInputs shouldContainExactly listOf("support_contacts")
        g.node("category_mix")!!.martInputs shouldContainExactly listOf("catalogue_current")
        g.node("price_changes")!!.martInputs shouldContainExactly listOf("price_history")
        g.upstream("channel_mix") shouldContain "raw.support_tickets"
        g.consumers("marts.support_contacts").map { it.mart } shouldContainAll listOf("ticket_backlog", "channel_mix")
        g.readers("raw.contracts", "terms").map { it.name } shouldContainAll listOf("contract_register", "contract_renewals")
        g.readers("raw.contracts", "terms").map { it.name } shouldNotContain "contract_events_daily"
    }

    @Test
    fun `consumers include marts that read a relation only through another mart`() {
        val g = MartGraph.of(listOf(
            mart("a", "SELECT id, phone FROM raw.tickets"),
            mart("b", "SELECT id FROM marts.a"),
            mart("c", "SELECT count(*) FROM marts.b"),
            mart("d", "SELECT id FROM raw.other"),
        ))
        val consumers = g.consumers("raw.tickets")
        consumers.map { it.mart } shouldContainExactly listOf("a", "b", "c")
        consumers.first { it.mart == "c" }.via shouldContainExactly listOf("a", "b")
        consumers.first { it.mart == "a" }.direct shouldBe true
        g.consumers("raw.tickets", "phone").map { it.mart } shouldContainExactly listOf("a", "b", "c")
        g.consumers("raw.tickets", "email").shouldBeEmpty()
        g.upstream("c") shouldContainExactly setOf("raw.tickets")
    }

    @Test
    fun `a mart reading one built after it, an unlisted one or meta is a problem`() {
        val g = MartGraph.of(listOf(
            mart("early", "SELECT * FROM marts.late"),
            mart("late", "SELECT * FROM raw.invoices"),
            mart("orphan", "SELECT * FROM marts.missing"),
            mart("peek", "SELECT * FROM meta.applied_batches"),
            Mart("misnamed", "CREATE OR REPLACE VIEW marts.other AS SELECT 1;"),
        ))
        val problems = g.problems()
        problems shouldContain "marts/early.sql: reads marts.late, which index.txt builds after it (line 2)"
        problems shouldContain "marts/orphan.sql: reads marts.missing, which index.txt does not list"
        problems shouldContain "marts/peek.sql: reads meta.applied_batches (marts read raw, hist and other marts, never meta)"
        problems shouldContain "marts/misnamed.sql: creates marts.other, not marts.misnamed"
        problems.size shouldBe 4
        MartGraphText.deps(g) shouldContain "PROBLEM marts/early.sql"
    }

    @Test
    fun `comments and string literals are not reads`() {
        val sql = """
            -- reads raw.invoices for the totals (no: this is a comment)
            /* marts.old_report was replaced */
            CREATE OR REPLACE VIEW marts.x AS
            SELECT 'raw.payments' AS label, 'it''s raw.refunds' AS note, p.amount
            FROM raw.payments_v2 p JOIN hist.payments_changes h ON h.id = p.id;
        """.trimIndent()
        SqlRelations.reads(sql) shouldBe sortedSetOf("hist.payments_changes", "raw.payments_v2")
        SqlRelations.creates(sql) shouldBe sortedSetOf("marts.x")
        SqlRelations.mentions(sql, "amount") shouldBe true
        SqlRelations.mentions(sql, "totals") shouldBe false
        SqlRelations.mentions(sql, "amoun") shouldBe false
    }

    @Test
    fun `the consumer text says how each mart is reached`() {
        val g = MartGraph.of(listOf(mart("a", "SELECT * FROM raw.t"), mart("b", "SELECT * FROM marts.a")))
        val text = MartGraphText.consumers(g, "raw.t", null)
        text shouldContain "a  (reads it)"
        text shouldContain "b  (through a)"
        MartGraphText.consumers(g, "raw.none", null) shouldBe "no mart reads raw.none\n"
    }
}
