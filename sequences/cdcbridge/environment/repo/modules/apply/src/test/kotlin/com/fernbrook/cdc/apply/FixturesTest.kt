package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.Codecs
import com.fernbrook.cdc.testkit.ShopRows
import com.fernbrook.cdc.testkit.ShopSchema
import com.fernbrook.cdc.testkit.WarehouseDump
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

/**
 * testkit's row generator and warehouse dumps, which the stream and integration tests rely on:
 * rows that do not depend on the order they are asked for, values every column's codec reads, and
 * dumps that say what differs.
 */
class FixturesTest {
    private val shop = ShopSchema.load()

    @Test
    fun `a row is the same whatever was generated before it`() {
        val a = ShopRows(shop)
        val b = ShopRows(shop)
        val forward = (1L..20L).map { a.row("payments", it) }
        val backward = (20L downTo 1L).map { b.row("payments", it) }.reversed()
        forward shouldBe backward
        a.version("payments", 5, 2) shouldBe b.version("payments", 5, 2)
        ShopRows(shop, seed = 1).row("payments", 5) shouldNotBe a.row("payments", 5)
    }

    @Test
    fun `every value of every table reads through the codec table`() {
        val rows = ShopRows(shop)
        for (t in shop.tables) for (id in 1L..30L) for (v in 0..2) {
            val row = rows.version(t.name, id, v)
            row.keys.toList() shouldBe t.columnNames
            for (c in t.columns) Codecs.decode(c.typeOid, c.typmod, row[c.name])
        }
    }

    @Test
    fun `a version keeps the key, moves updated_at on and changes something else`() {
        val rows = ShopRows(shop)
        for (t in shop.tables) for (id in 1L..10L) {
            val v0 = rows.row(t.name, id)
            val v1 = rows.version(t.name, id, 1)
            rows.key(t.name, v1) shouldBe rows.key(t.name, v0)
            if ("updated_at" in v0) (v1.getValue("updated_at")!! > v0.getValue("updated_at")!!) shouldBe true
        }
        val tickets = rows.version("support_tickets", 3, 1)
        ShopRows.VOCABULARY.getValue("support_tickets.status").contains(tickets["status"]) shouldBe true
        rows.row("support_tickets", 3)["requester_email"]!! shouldContain ".test"
    }

    @Test
    fun `dump differences name the rows each side has alone`() {
        val a = listOf(listOf("1", "x"), listOf("2", "y"))
        val b = listOf(listOf("1", "x"), listOf("2", "z"), listOf("3", null))
        WarehouseDump.difference(a, a) shouldBe null
        val d = WarehouseDump.difference(a, b)!!
        d shouldContain "2 row(s) against 3"
        d shouldContain "only left (1): [2, y]"
        d shouldContain "only right (2): [2, z]; [3, null]"
        WarehouseDump.difference(a, a.reversed())!! shouldContain "another order"
    }
}
