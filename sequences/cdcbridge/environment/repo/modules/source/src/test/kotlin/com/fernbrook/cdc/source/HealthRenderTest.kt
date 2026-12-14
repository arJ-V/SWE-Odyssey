package com.fernbrook.cdc.source

import com.fernbrook.cdc.source.HealthFixtures.check
import com.fernbrook.cdc.source.HealthFixtures.publication
import com.fernbrook.cdc.source.HealthFixtures.refs
import com.fernbrook.cdc.source.HealthFixtures.settings
import com.fernbrook.cdc.source.HealthFixtures.slot
import com.fernbrook.cdc.source.HealthFixtures.snapshot
import com.fernbrook.cdc.source.HealthFixtures.table
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import io.kotest.matchers.string.shouldStartWith
import org.junit.jupiter.api.Test

class HealthRenderTest {
    private fun report() = check(
        snapshot(
            slots = listOf(slot(HealthFixtures.SLOT), slot("rh_spring", database = "store_rh_spring", active = true, pid = 77)),
            publication = publication("app.widgets", publish = listOf("insert", "update")),
            identities = listOf(table("app.widgets"), table("app.labels", mode = IdentityMode.NOTHING)),
            settings = settings(keep = null),
        ),
        refs("widgets" to "app.widgets", "labels" to "app.labels"),
    )

    @Test
    fun `the text report has every section in order`() {
        val text = HealthText.render(report())
        text shouldStartWith "source store: PostgreSQL 16.4, wal_level logical"
        val order = listOf("\nslots\n", "\npublication pub_test", "\nreplica identity\n", "\nnote    S104")
        order.map { text.indexOf(it) }.zipWithNext().all { (a, b) -> a in 0 until b } shouldBe true
        text shouldContain "at 3/1B000000; slots 2 of 10, wal senders 0 of 10"
        text shouldContain "publishes insert, update; publish_via_partition_root off; 1 table(s) by name"
        text shouldContain "published, no tables.yaml entry: none"
        text shouldContain "warning S302  app.labels (labels): not in pub_test"
        text shouldContain "warning S402  app.labels: identity nothing"
        text shouldContain "0 error(s), 2 warning(s), 1 note(s)"
    }

    @Test
    fun `slot rows show role, activity, behind and retention`() {
        val text = HealthText.slots(report())
        val bridge = text.lines().first { it.trim().startsWith(HealthFixtures.SLOT) }
        bridge shouldContain "bridge"
        bridge shouldContain "3/1A000000"
        bridge shouldContain "16 MB"
        bridge shouldContain "17 MB"
        bridge shouldContain "reserved"
        text.lines().first { it.trim().startsWith("rh_spring") } shouldContain "yes (77)"
    }

    @Test
    fun `sections can be chosen, and notes left out`() {
        val text = HealthText.render(report(), setOf(HealthSection.FINDINGS), notes = false)
        text shouldNotContain "slots"
        text shouldNotContain "S104"
        text shouldContain "S302"
        text shouldContain "1 note(s)"
        HealthText.render(report(), setOf(HealthSection.SERVER)).lines().size shouldBe 3
    }

    @Test
    fun `section names parse and unknown ones are refused with the list`() {
        HealthSection.parse(" Slots ") shouldBe HealthSection.SLOTS
        val e = shouldThrow<IllegalArgumentException> { HealthSection.parse("lag") }
        e.message!! shouldContain "server, slots, publication, identity, findings"
    }

    @Test
    fun `a missing publication and an empty cluster render plainly`() {
        val r = check(snapshot(slots = emptyList(), publication = null, identities = emptyList()), emptyList())
        val text = HealthText.render(r)
        text shouldContain "slots: none"
        text shouldContain "publication pub_test: missing"
        text shouldContain "replica identity: no tables"
        text shouldContain "error   S201  bridge_test: no such slot at the source"
    }

    @Test
    fun `partitioned tables show their partitions in the identity and publication sections`() {
        val leaves = listOf(
            LeafIdentity("app.events_2025_01", IdentityMode.DEFAULT, true, null),
            LeafIdentity("app.events_2025_02", IdentityMode.NOTHING, true, null),
        )
        val pub = publication("app.events_2025_01", "app.events_2025_02",
            roots = leaves.associate { it.relation to "app.events" },
            members = listOf(PublicationMember("app.events", "partitioned table", null, null)))
        val r = check(snapshot(publication = pub, identities = listOf(table("app.events", leaves = leaves))), refs("events" to "app.events"))
        HealthText.publication(r.membership) shouldContain "as partitions (2 of 2 partition(s))"
        HealthText.identity(r.identities) shouldContain "(partitioned, 2 partition(s), 1 without a usable identity)"
    }

    @Test
    fun `the json document carries the same report`() {
        val json = HealthJson.render(report())
        json shouldStartWith "{\n  \"database\": \"store\",\n  \"current_lsn\": \"3/1B000000\","
        json shouldContain "\"max_slot_wal_keep_size\": null"
        json shouldContain "\"role\": \"rehearsal\""
        json shouldContain "\"behind_bytes\": 16777216"
        json shouldContain "\"state\": \"not_published\""
        json shouldContain "\"refuses_update_and_delete\": true"
        json shouldContain "\"code\": \"S402\""
        json shouldContain "\"summary\": {\n    \"errors\": 0,\n    \"warnings\": 2,\n    \"notes\": 1\n  }"
        json.count { it == '{' } shouldBe json.count { it == '}' }
        json.count { it == '[' } shouldBe json.count { it == ']' }
    }

    @Test
    fun `the json document keys come in a fixed order`() {
        val doc = HealthJson.document(report())
        doc.keys.toList() shouldBe listOf("database", "current_lsn", "server", "bridge_slot", "slots", "wal_senders",
            "publication", "identities", "findings", "summary")
    }
}
