package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.BeginMessage
import com.fernbrook.cdc.core.Cell
import com.fernbrook.cdc.core.CommitMessage
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.OriginMessage
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.RelationMessage
import com.fernbrook.cdc.core.TruncateMessage
import com.fernbrook.cdc.core.UpdateMessage
import com.fernbrook.cdc.testkit.FixtureColumn
import com.fernbrook.cdc.testkit.ShopRows
import com.fernbrook.cdc.testkit.ShopSchema
import com.fernbrook.cdc.testkit.StreamSimulator
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.types.shouldBeInstanceOf
import org.junit.jupiter.api.Test
import java.time.Instant

/**
 * testkit's stream simulator keeps the protocol's rules, so the tests built on it (here and in
 * other modules) test the bridge and not a stream no source would send. testkit has no tests of
 * its own (no test engine in its build); its fixtures are tested where they are first used.
 */
class StreamSimulatorTest {
    private val shop = ShopSchema.load()
    private val rows = ShopRows(shop)

    @Test
    fun `begin names the commit's position, and positions only grow`() {
        val sim = StreamSimulator(shop, start = Lsn(0x5_0000_0000L), clock = Instant.parse("2025-05-01T12:00:00Z"))
        val a = sim.transaction { insert("invoices", rows.row("invoices", 1)) }
        sim.skip(0x10_0000)
        val b = sim.transaction { insert("invoices", rows.row("invoices", 2)); insert("payments", rows.row("payments", 1)) }
        val messages = sim.stream()
        messages.map { it.lsn }.zipWithNext().all { (x, y) -> x <= y } shouldBe true
        val decoded = messages.map { PgOutputDecoder.decode(it.bytes) }
        val begins = decoded.filterIsInstance<BeginMessage>()
        val commits = decoded.filterIsInstance<CommitMessage>()
        begins.map { it.finalLsn } shouldBe commits.map { it.commitLsn }
        commits.map { it.endLsn } shouldBe listOf(a.endLsn, b.endLsn)
        begins.map { it.xid } shouldBe listOf(a.xid, b.xid)
        (b.commitLsn.value - a.endLsn.value > 0x10_0000) shouldBe true
        commits.map { it.commitTime } shouldBe listOf(Instant.parse("2025-05-01T12:00:00Z"), Instant.parse("2025-05-01T12:00:01Z"))
        (sim.position > b.endLsn) shouldBe true
    }

    @Test
    fun `the decoded stream holds the rows as the fixture made them`() {
        val sim = StreamSimulator(shop)
        val row = rows.row("contracts", 3)
        sim.transaction { insert("contracts", row) }
        val change = sim.decoded().single().changes.single()
        change.table shouldBe "app.contracts"
        change.newValues!!.keys.toList() shouldBe shop.table("contracts").columnNames
        change.newValues!!["title"] shouldBe row["title"]
        change.newValues!!["id"] shouldBe 3L
        change.relation.identityColumns shouldBe listOf("id")
    }

    @Test
    fun `a shape change is described before the next change, and only then`() {
        val sim = StreamSimulator(shop)
        val events = shop.table("contract_events")
        sim.transaction { insert("contract_events", rows.row("contract_events", 1)) }
        sim.transaction { insert("contract_events", rows.row("contract_events", 2)) }
        sim.alter(events.withColumns(FixtureColumn("source_system", "text", 25, -1, false)))
        sim.transaction { insert("contract_events", rows.row("contract_events", 3) + ("source_system" to "crm")) }
        val kinds = sim.stream().map { it.kind }.joinToString("")
        kinds shouldBe "BRICBICBRIC"
        val relations = sim.stream().map { PgOutputDecoder.decode(it.bytes) }.filterIsInstance<RelationMessage>()
        relations.map { it.columns.size } shouldBe listOf(6, 7)
        relations.map { it.relationId }.toSet().size shouldBe 1
        sim.decoded().last().changes.single().newValues!!["source_system"] shouldBe "crm"
        shouldThrow<IllegalArgumentException> { sim.alter(events.copy(key = listOf("id", "at"))) }.message shouldContain "keeps the key"
    }

    @Test
    fun `truncates, origins and unchanged cells come out as the protocol has them`() {
        val sim = StreamSimulator(shop)
        val row = rows.row("invoices", 1)
        sim.transaction {
            origin("node_b")
            insert("invoices", row)
            update("invoices", row + mapOf("status" to "paid", "notes" to StreamSimulator.UNCHANGED))
            truncate("price_lists", "products", options = 1)
        }
        val decoded = sim.stream().map { PgOutputDecoder.decode(it.bytes) }
        decoded.filterIsInstance<OriginMessage>().single().name shouldBe "node_b"
        val update = decoded.filterIsInstance<UpdateMessage>().single()
        val notes = shop.table("invoices").columnNames.indexOf("notes")
        update.newTuple.cells[notes] shouldBe Cell.Unchanged
        update.oldTuple shouldBe null
        val truncate = decoded.filterIsInstance<TruncateMessage>().single()
        truncate.options shouldBe 1
        truncate.relationIds shouldBe listOf(sim.relationId("price_lists"), sim.relationId("products"))
        // both truncated tables are described first, as the source does
        decoded.filterIsInstance<RelationMessage>().map { it.name } shouldBe listOf("invoices", "price_lists", "products")
    }

    @Test
    fun `old keys and deletes carry exactly the key`() {
        val sim = StreamSimulator(shop)
        sim.transaction {
            update("addresses", rows.row("addresses", 8), oldKey = mapOf("id" to "7"))
            delete("addresses", mapOf("id" to "8"))
        }
        val (moved, gone) = sim.decoded().single().changes
        moved.oldValues!!.filterValues { it != null } shouldBe mapOf("id" to 7L)
        gone.newValues shouldBe null
        gone.oldValues!!.filterValues { it != null } shouldBe mapOf("id" to 8L)
        shouldThrow<IllegalArgumentException> {
            sim.transaction { update("addresses", rows.row("addresses", 9), oldKey = mapOf("id" to "9", "city" to "x")) }
        }.message shouldContain "exactly the key"
    }

    @Test
    fun `an unknown column or table is refused instead of sent as NULL`() {
        val sim = StreamSimulator(shop)
        shouldThrow<IllegalArgumentException> { sim.transaction { insert("invoices", mapOf("id" to "1", "colour" to "red")) } }
            .message shouldContain "no column(s) [colour]"
        shouldThrow<IllegalArgumentException> { sim.transaction { insert("app.nowhere", mapOf("id" to "1")) } }
            .message shouldContain "no table app.nowhere"
        shouldThrow<IllegalArgumentException> { sim.transaction { } }.message shouldContain "empty transaction"
        sim.transactions shouldBe emptyList()
        PgOutputDecoder.decode(StreamSimulator(shop).apply { transaction { insert("refunds", rows.row("refunds", 1)) } }.stream()[0].bytes)
            .shouldBeInstanceOf<BeginMessage>()
    }
}
