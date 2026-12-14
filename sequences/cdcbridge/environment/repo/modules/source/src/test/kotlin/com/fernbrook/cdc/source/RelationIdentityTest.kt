package com.fernbrook.cdc.source

import com.fernbrook.cdc.source.HealthFixtures.pk
import com.fernbrook.cdc.source.HealthFixtures.table
import com.fernbrook.cdc.source.HealthFixtures.unique
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class RelationIdentityTest {
    @Test
    fun `relreplident letters map to modes`() {
        IdentityMode.of("d") shouldBe IdentityMode.DEFAULT
        IdentityMode.of("i") shouldBe IdentityMode.INDEX
        IdentityMode.of("f") shouldBe IdentityMode.FULL
        IdentityMode.of("n") shouldBe IdentityMode.NOTHING
        shouldThrow<IllegalArgumentException> { IdentityMode.of("x") }
    }

    @Test
    fun `default with a primary key sends the key`() {
        val t = table("app.widgets")
        t.oldKeyColumns shouldBe listOf("id")
        t.refusesUpdates shouldBe false
        t.describe() shouldBe "default (primary key widgets_pkey: id)"
        t.keyMatches(listOf("id")) shouldBe true
        t.keyMatches(listOf("id", "name")) shouldBe false
    }

    @Test
    fun `default without a primary key sends nothing and is refused`() {
        val t = table("app.parts", indexes = listOf(unique("parts_uk", "widget_id", "part_no")))
        t.oldKeyColumns shouldBe null
        t.refusesUpdates shouldBe true
        t.describe() shouldBe "default, no primary key"
        t.keyMatches(listOf("widget_id", "part_no")) shouldBe false
        t.eligibleKeys.map { it.name } shouldContainExactly listOf("parts_uk")
    }

    @Test
    fun `using index sends the index columns in any order of the key`() {
        val t = table("app.parts", mode = IdentityMode.INDEX,
            indexes = listOf(unique("parts_uk", "widget_id", "part_no", identity = true)))
        t.oldKeyColumns shouldBe listOf("widget_id", "part_no")
        t.refusesUpdates shouldBe false
        t.keyMatches(listOf("part_no", "widget_id")) shouldBe true
        t.describe() shouldBe "index parts_uk (widget_id, part_no)"
    }

    @Test
    fun `using index with the index gone behaves as nothing`() {
        val t = table("app.parts", mode = IdentityMode.INDEX, indexes = listOf(unique("parts_uk", "widget_id", "part_no")))
        t.identityIndex shouldBe null
        t.oldKeyColumns shouldBe null
        t.refusesUpdates shouldBe true
        t.describe() shouldBe "index (none marked)"
    }

    @Test
    fun `full sends every column, so any key of existing columns is carried`() {
        val t = table("app.notes", mode = IdentityMode.FULL)
        t.oldKeyColumns shouldBe listOf("id", "name", "updated_at")
        t.refusesUpdates shouldBe false
        t.keyMatches(listOf("id")) shouldBe true
        t.keyMatches(listOf("missing")) shouldBe false
        t.keyMatches(emptyList()) shouldBe false
    }

    @Test
    fun `nothing is refused whatever keys exist`() {
        val t = table("app.labels", mode = IdentityMode.NOTHING)
        t.oldKeyColumns shouldBe null
        t.refusesUpdates shouldBe true
        t.describe() shouldBe "nothing"
        t.eligibleKeys.map { it.name } shouldContainExactly listOf("labels_pkey")
    }

    @Test
    fun `an index Postgres would not take says why`() {
        unique("a", "x", notNull = false).refusals() shouldContainExactly listOf("over a nullable column")
        unique("b", "x", partial = true).refusals() shouldContainExactly listOf("partial")
        unique("c", "x", valid = false, deferrable = true).refusals() shouldContainExactly listOf("invalid", "deferrable")
        unique("d", "x").refusals().shouldBeEmpty()
    }

    @Test
    fun `eligible keys list the primary key first, then by name`() {
        val t = table("app.items", indexes = listOf(unique("items_sku_uk", "sku"), unique("items_code_uk", "code", notNull = false), pk("items_pkey", "id")))
        t.eligibleKeys.map { it.name } shouldContainExactly listOf("items_pkey", "items_sku_uk")
    }

    @Test
    fun `a partitioned table is as publishable as its partitions`() {
        val good = listOf(
            LeafIdentity("app.events_2025_01", IdentityMode.DEFAULT, true, null),
            LeafIdentity("app.events_2025_02", IdentityMode.DEFAULT, true, null),
        )
        table("app.events", leaves = good).refusesUpdates shouldBe false
        val mixed = good + LeafIdentity("app.events_2025_03", IdentityMode.NOTHING, true, null)
        val t = table("app.events", leaves = mixed)
        t.partitioned shouldBe true
        t.refusesUpdates shouldBe true
        t.refusingLeaves.map { it.relation } shouldContainExactly listOf("app.events_2025_03")
    }

    @Test
    fun `leaf identities follow the same rules as tables`() {
        LeafIdentity("p", IdentityMode.FULL, false, null).refusesUpdates shouldBe false
        LeafIdentity("p", IdentityMode.DEFAULT, false, null).refusesUpdates shouldBe true
        LeafIdentity("p", IdentityMode.INDEX, false, "p_uk").refusesUpdates shouldBe false
        LeafIdentity("p", IdentityMode.INDEX, false, null).refusesUpdates shouldBe true
    }
}
