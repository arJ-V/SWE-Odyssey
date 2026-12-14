package com.fernbrook.cdc.source

import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TableEntry
import com.fernbrook.cdc.policy.TablesFile
import com.fernbrook.cdc.source.HealthFixtures.publication
import com.fernbrook.cdc.source.HealthFixtures.refs
import com.fernbrook.cdc.source.HealthFixtures.table
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class MembershipTest {
    private val leaves = listOf(
        LeafIdentity("app.events_2025_01", IdentityMode.DEFAULT, true, null),
        LeafIdentity("app.events_2025_02", IdentityMode.DEFAULT, true, null),
    )
    private val identities = mapOf(
        "app.widgets" to table("app.widgets"),
        "app.labels" to table("app.labels"),
        "app.events" to table("app.events", leaves = leaves),
        "app.ghost" to null,
    )

    @Test
    fun `policy refs come from tables yaml sorted by table`() {
        val policy = Policy(TablesFile(version = 3, publication = "pub_test", tables = mapOf(
            "widgets" to TableEntry(source = "app.widgets", key = listOf("id")),
            "labels" to TableEntry(source = "app.labels", key = listOf("id")),
        )))
        PolicyTableRef.of(policy) shouldContainExactly listOf(
            PolicyTableRef("labels", "app.labels", listOf("id")),
            PolicyTableRef("widgets", "app.widgets", listOf("id")),
        )
    }

    @Test
    fun `each entry is published, missing from the publication, or missing at the source`() {
        val m = MembershipReport.build("pub_test", publication("app.widgets"),
            refs("widgets" to "app.widgets", "labels" to "app.labels", "ghost" to "app.ghost"), identities)
        m.row("widgets")!!.state shouldBe MembershipState.PUBLISHED
        m.row("labels")!!.state shouldBe MembershipState.NOT_PUBLISHED
        m.row("ghost")!!.state shouldBe MembershipState.MISSING
        m.unclaimed.shouldBeEmpty()
        m.inState(MembershipState.NOT_PUBLISHED).map { it.ref.table } shouldContainExactly listOf("labels")
    }

    @Test
    fun `published tables no entry names are unclaimed`() {
        val m = MembershipReport.build("pub_test", publication("app.widgets", "app.shipments", "app.zones"),
            refs("widgets" to "app.widgets"), identities)
        m.unclaimed shouldContainExactly listOf("app.shipments", "app.zones")
    }

    @Test
    fun `leaves published without the partition root count as partitions, not as the table`() {
        val pub = publication("app.events_2025_01", "app.events_2025_02",
            roots = mapOf("app.events_2025_01" to "app.events", "app.events_2025_02" to "app.events"),
            members = listOf(PublicationMember("app.events", "partitioned table", null, null)))
        val m = MembershipReport.build("pub_test", pub, refs("events" to "app.events"), identities)
        val row = m.row("events")!!
        row.state shouldBe MembershipState.AS_PARTITIONS
        row.leavesPublished shouldBe 2
        row.leavesTotal shouldBe 2
        m.unclaimed.shouldBeEmpty()
    }

    @Test
    fun `with the partition root published the table is published under its own name`() {
        val pub = publication("app.events", viaRoot = true)
        val m = MembershipReport.build("pub_test", pub, refs("events" to "app.events"), identities)
        m.row("events")!!.state shouldBe MembershipState.PUBLISHED
    }

    @Test
    fun `an unclaimed leaf is reported as its partitioned table, once`() {
        val pub = publication("app.events_2025_01", "app.events_2025_02",
            roots = mapOf("app.events_2025_01" to "app.events", "app.events_2025_02" to "app.events"))
        val m = MembershipReport.build("pub_test", pub, refs("widgets" to "app.widgets"), identities)
        m.unclaimed shouldContainExactly listOf("app.events")
    }

    @Test
    fun `an unpublished partitioned table still counts its partitions`() {
        val m = MembershipReport.build("pub_test", publication("app.widgets"), refs("events" to "app.events"), identities)
        val row = m.row("events")!!
        row.state shouldBe MembershipState.NOT_PUBLISHED
        row.leavesTotal shouldBe 2
    }

    @Test
    fun `column lists and row filters travel with the row`() {
        val pub = publication("app.widgets",
            members = listOf(PublicationMember("app.widgets", "table", listOf("id", "name"), "(price > 0)")))
        val row = MembershipReport.build("pub_test", pub, refs("widgets" to "app.widgets"), identities).row("widgets")!!
        row.columnList shouldContainExactly listOf("id", "name")
        row.rowFilter shouldBe "(price > 0)"
    }

    @Test
    fun `without the publication nothing is published`() {
        val m = MembershipReport.build("pub_test", null, refs("widgets" to "app.widgets", "ghost" to "app.ghost"), identities)
        m.exists shouldBe false
        m.row("widgets")!!.state shouldBe MembershipState.NOT_PUBLISHED
        m.row("ghost")!!.state shouldBe MembershipState.MISSING
    }

    @Test
    fun `the publication answers what it publishes`() {
        val p = publication("app.widgets", publish = listOf("insert"))
        p.publishes("insert") shouldBe true
        p.needsIdentity shouldBe false
        publication("app.widgets", publish = listOf("insert", "delete")).needsIdentity shouldBe true
        p.rootOf("app.widgets") shouldBe "app.widgets"
        p.info().tables shouldContainExactly listOf("app.widgets")
    }
}
