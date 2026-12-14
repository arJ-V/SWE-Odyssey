package com.fernbrook.cdc.source

import com.fernbrook.cdc.policy.Severity
import com.fernbrook.cdc.source.HealthFixtures.check
import com.fernbrook.cdc.source.HealthFixtures.codes
import com.fernbrook.cdc.source.HealthFixtures.finding
import com.fernbrook.cdc.source.HealthFixtures.publication
import com.fernbrook.cdc.source.HealthFixtures.refs
import com.fernbrook.cdc.source.HealthFixtures.settings
import com.fernbrook.cdc.source.HealthFixtures.slot
import com.fernbrook.cdc.source.HealthFixtures.snapshot
import com.fernbrook.cdc.source.HealthFixtures.table
import com.fernbrook.cdc.source.HealthFixtures.unique
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.collections.shouldNotContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class SourceHealthTest {
    @Test
    fun `a healthy source has no findings and exits 0`() {
        val r = check(snapshot())
        r.findings.shouldBeEmpty()
        r.exitCode() shouldBe 0
        r.exitCode(strict = true) shouldBe 0
        r.summary() shouldBe "0 error(s), 0 warning(s), 0 note(s)"
    }

    // --- S1xx: settings

    @Test
    fun `wal_level below logical is an error`() {
        val r = check(snapshot(settings = settings(walLevel = "replica")))
        r.finding("S101").message shouldBe "is replica"
        r.exitCode() shouldBe 1
    }

    @Test
    fun `slots and senders near their maximum are warnings`() {
        val slots = (1..7).map { slot("consumer_$it") } + slot(HealthFixtures.SLOT)
        val senders = (1..8).map { WalSender(100 + it, "u", "a", "streaming", null, null, null, null, "async", true) }
        val r = check(snapshot(slots = slots, settings = settings(maxSlots = 10, maxSenders = 10),
            activity = ActivityView(senders, emptyList(), emptyList(), 0)))
        r.finding("S102").message shouldBe "8 of 10 in use"
        r.finding("S103").message shouldBe "8 of 10 in use"
        r.exitCode() shouldBe 0
        r.exitCode(strict = true) shouldBe 1
    }

    @Test
    fun `below the share nothing is said`() {
        val slots = (1..6).map { slot("consumer_$it") } + slot(HealthFixtures.SLOT)
        check(snapshot(slots = slots, settings = settings(maxSlots = 10))).codes() shouldNotContain "S102"
    }

    @Test
    fun `unlimited retention, another version and recovery are notes`() {
        val r = check(snapshot(settings = settings(keep = null, version = 150008, recovery = true)))
        r.codes() shouldContainExactly listOf("S104", "S105", "S106")
        r.finding("S105").message shouldBe "PostgreSQL 15.8"
        r.exitCode(strict = true) shouldBe 0
    }

    // --- S2xx: slots

    @Test
    fun `a missing bridge slot is an error`() {
        val r = check(snapshot(slots = listOf(slot("search_indexer"))))
        r.finding("S201").subject shouldBe HealthFixtures.SLOT
        r.exitCode() shouldBe 1
    }

    @Test
    fun `the bridge slot must be pgoutput, logical and in the bridge's database`() {
        check(snapshot(slots = listOf(slot(HealthFixtures.SLOT, plugin = "wal2json")))).finding("S202").message shouldBe
            "logical slot, plugin wal2json"
        check(snapshot(slots = listOf(slot(HealthFixtures.SLOT, type = "physical", plugin = null, database = null))))
            .finding("S202").message shouldBe "physical slot, plugin none"
        check(snapshot(slots = listOf(slot(HealthFixtures.SLOT, database = "store_copy")))).finding("S203").message shouldBe
            "slot is in database store_copy; the bridge reads store"
    }

    @Test
    fun `an active bridge slot is a note naming the process`() {
        val r = check(snapshot(slots = listOf(slot(HealthFixtures.SLOT, active = true, pid = 321))))
        r.finding("S210").message shouldBe "active (pid 321)"
        r.exitCode(strict = true) shouldBe 0
    }

    @Test
    fun `lost and unreserved slots are reported whoever owns them`() {
        val r = check(snapshot(slots = listOf(
            slot(HealthFixtures.SLOT),
            slot("search_indexer", wal = WalStatus.LOST),
            slot("rh_spring", wal = WalStatus.UNRESERVED, safeWalSize = 3L shl 20),
        )))
        r.finding("S204").subject shouldBe "search_indexer"
        r.finding("S205").message shouldBe "wal_status unreserved, 3072 kB until removal"
        r.exitCode() shouldBe 1
    }

    @Test
    fun `an inactive slot over the threshold is a warning with its retention`() {
        val r = check(
            snapshot(slots = listOf(slot(HealthFixtures.SLOT), slot("search_indexer", restart = "2/F0000000", confirmed = "2/F8000000"))),
            thresholds = HealthThresholds(inactiveRetainedBytes = 256L shl 20),
        )
        val f = r.finding("S206")
        f.subject shouldBe "search_indexer"
        f.message shouldContain "inactive other slot; retains 688 MB"
        f.message shouldContain "from 2/F0000000"
    }

    @Test
    fun `an active slot is never reported for retention`() {
        val r = check(
            snapshot(slots = listOf(slot(HealthFixtures.SLOT, restart = "2/00000000", active = true, pid = 9))),
            thresholds = HealthThresholds(inactiveRetainedBytes = 1),
        )
        r.codes() shouldNotContain "S206"
    }

    @Test
    fun `more rehearsal slots than allowed is a warning listing them`() {
        val rehearsals = listOf("rh_a", "rh_b", "rh_c", "rh_d").map { slot(it, database = "store_rh_${it.removePrefix("rh_")}") }
        val r = check(snapshot(slots = listOf(slot(HealthFixtures.SLOT)) + rehearsals))
        r.finding("S207").message shouldBe "4 rehearsal slot(s): rh_a, rh_b, rh_c, rh_d"
        // A rehearsal slot in its clone's database is not a bridge-slot database mismatch.
        r.codes() shouldNotContain "S203"
    }

    @Test
    fun `conflicting, old catalog_xmin and temporary slots`() {
        val r = check(snapshot(slots = listOf(
            slot(HealthFixtures.SLOT),
            slot("standby_reader", conflicting = true),
            slot("slow_consumer", catalogXminAge = 150_000_000),
            slot("tool_1234", temporary = true, active = true, pid = 55),
        )))
        r.finding("S208").subject shouldBe "standby_reader"
        r.finding("S209").message shouldBe "catalog_xmin is 150000000 transactions old"
        r.finding("S211").message shouldBe "temporary, held by pid 55"
    }

    @Test
    fun `spilled transactions are a note with the volume`() {
        val stats = SlotDecodingStats(HealthFixtures.SLOT, spillTxns = 4, spillCount = 9, spillBytes = 300L shl 20,
            streamTxns = 0, streamBytes = 0, statsReset = null)
        val r = check(snapshot(activity = ActivityView(emptyList(), listOf(stats), emptyList(), 0)))
        r.finding("S503").message shouldBe "4 transaction(s) spilled, 300 MB in total"
        r.slots.single().stats shouldBe stats
    }

    // --- S3xx: the publication

    @Test
    fun `a missing publication is an error that lists what exists`() {
        val other = publication("app.widgets", name = "analytics_pub")
        val snap = snapshot(publication = null).copy(publications = listOf(other.name))
        val r = check(snap)
        r.finding("S301").message shouldBe "no such publication at the source (it has: analytics_pub)"
        r.membership.exists shouldBe false
    }

    @Test
    fun `a publication without inserts or updates is an error`() {
        check(snapshot(publication = publication("app.widgets", publish = listOf("insert")))).finding("S305").message shouldBe
            "does not publish update"
    }

    @Test
    fun `entries not published, published tables without entries, and missing relations`() {
        val r = check(
            snapshot(
                publication = publication("app.widgets", "app.shipments"),
                identities = listOf(table("app.widgets"), table("app.labels"), table("app.shipments")),
                missing = listOf("app.ghost"),
            ),
            refs("widgets" to "app.widgets", "labels" to "app.labels", "ghost" to "app.ghost"),
        )
        r.finding("S302").subject shouldBe "app.labels (labels)"
        r.finding("S302").message shouldBe "not in pub_test"
        r.finding("S303").subject shouldBe "app.shipments"
        r.finding("S308").subject shouldBe "app.ghost (ghost)"
    }

    @Test
    fun `partitions published under their own names are a warning`() {
        val leaves = listOf("app.events_2025_01", "app.events_2025_02", "app.events_2025_03")
            .map { LeafIdentity(it, IdentityMode.DEFAULT, true, null) }
        val pub = publication(*leaves.map { it.relation }.toTypedArray(), roots = leaves.associate { it.relation to "app.events" },
            members = listOf(PublicationMember("app.events", "partitioned table", null, null)))
        val r = check(snapshot(publication = pub, identities = listOf(table("app.events", leaves = leaves))), refs("events" to "app.events"))
        r.finding("S304").message shouldBe "3 of 3 partition(s) published under their own names"
        r.codes() shouldNotContain "S303"
    }

    @Test
    fun `column lists and row filters are warnings`() {
        val pub = publication("app.widgets", members = listOf(PublicationMember("app.widgets", "table", listOf("id", "name"), "(name <> '')")))
        val r = check(snapshot(publication = pub))
        r.findings.filter { it.code == "S306" }.map { it.message } shouldContainExactly
            listOf("column list (id, name)", "row filter (name <> '')")
    }

    @Test
    fun `publications that take in tables by themselves are notes`() {
        val r = check(snapshot(publication = publication("app.widgets", allTables = true)))
        r.finding("S307").message shouldBe "FOR ALL TABLES"
        check(snapshot(publication = publication("app.widgets", schemas = listOf("app")))).finding("S307").message shouldBe
            "FOR TABLES IN SCHEMA app"
    }

    // --- S4xx: identities

    @Test
    fun `a published table that refuses updates is an error`() {
        val r = check(snapshot(identities = listOf(table("app.widgets", mode = IdentityMode.NOTHING))))
        r.finding("S401").message shouldBe "identity nothing; pub_test publishes update and delete"
        r.exitCode() shouldBe 1
    }

    @Test
    fun `an insert-only publication needs no identity`() {
        val r = check(snapshot(
            publication = publication("app.widgets", publish = listOf("insert", "update")).copy(publish = listOf("insert")),
            identities = listOf(table("app.widgets", mode = IdentityMode.NOTHING)),
        ))
        r.codes() shouldNotContain "S401"
    }

    @Test
    fun `an unpublished entry that would be refused is a warning`() {
        val r = check(
            snapshot(identities = listOf(table("app.widgets"), table("app.parts", indexes = listOf(unique("parts_uk", "widget_id", "part_no"))))),
            refs("widgets" to "app.widgets") + PolicyTableRef("parts", "app.parts", listOf("widget_id", "part_no")),
        )
        r.finding("S402").message shouldBe "identity default, no primary key"
        // The key mismatch is not reported on top of a missing identity.
        r.codes() shouldNotContain "S403"
    }

    @Test
    fun `a merge key other than the identity is a warning`() {
        val r = check(snapshot(), listOf(PolicyTableRef("widgets", "app.widgets", listOf("name"))))
        r.finding("S403").message shouldBe "tables.yaml key (name); identity default (primary key widgets_pkey: id)"
    }

    @Test
    fun `an index identity without its index, and full identities`() {
        val r = check(
            snapshot(
                publication = publication("app.widgets", "app.notes", publish = listOf("insert", "update")),
                identities = listOf(table("app.widgets", mode = IdentityMode.INDEX), table("app.notes", mode = IdentityMode.FULL)),
            ),
            refs("widgets" to "app.widgets", "notes" to "app.notes"),
        )
        r.finding("S404").subject shouldBe "app.widgets"
        r.finding("S405").subject shouldBe "app.notes"
        r.finding("S401").subject shouldBe "app.widgets"
    }

    @Test
    fun `a table neither published nor named is listed but not judged`() {
        val r = check(snapshot(identities = listOf(table("app.widgets"), table("app.legacy", mode = IdentityMode.FULL),
            table("app.scratch", mode = IdentityMode.NOTHING))))
        r.codes().shouldBeEmpty()
        r.identities.map { it.relation } shouldContainExactly listOf("app.legacy", "app.scratch", "app.widgets")
    }

    @Test
    fun `partitions without an identity are a warning, and all of them an error once published`() {
        val leaves = listOf(
            LeafIdentity("app.events_2025_01", IdentityMode.DEFAULT, true, null),
            LeafIdentity("app.events_2025_02", IdentityMode.NOTHING, true, null),
        )
        val some = check(snapshot(publication = publication("app.events", viaRoot = true),
            identities = listOf(table("app.events", leaves = leaves))), refs("events" to "app.events"))
        some.finding("S406").message shouldBe "1 of 2 partition(s): app.events_2025_02 nothing"
        some.codes() shouldNotContain "S401"

        val none = leaves.map { it.copy(mode = IdentityMode.NOTHING) }
        val all = check(snapshot(publication = publication("app.events", viaRoot = true),
            identities = listOf(table("app.events", leaves = none))), refs("events" to "app.events"))
        all.codes() shouldContain "S401"
    }

    @Test
    fun `a column list that leaves out identity columns is an error`() {
        val pub = publication("app.widgets", members = listOf(PublicationMember("app.widgets", "table", listOf("name"), null)))
        check(snapshot(publication = pub)).finding("S407").message shouldBe "column list leaves out id"
    }

    // --- S5xx: activity

    @Test
    fun `long transactions are warnings with who holds them`() {
        val tx = OpenTransaction(42, "store_app", "bulk-fix", "store", "idle in transaction", 1_800, 12)
        val r = check(snapshot(activity = ActivityView(emptyList(), emptyList(), listOf(tx), 3)))
        r.finding("S501").message shouldBe
            "transaction open 1800 s (user store_app, application bulk-fix, database store, idle in transaction)"
        r.finding("S502").message shouldBe "3 process(es) of other roles"
    }

    // --- the report

    @Test
    fun `findings sort by code, then subject`() {
        val r = check(snapshot(slots = listOf(slot("zeta", wal = WalStatus.LOST), slot("alpha", wal = WalStatus.LOST)),
            settings = settings(keep = null)))
        r.findings.map { "${it.code} ${it.subject}" } shouldContainExactly
            listOf("S104 max_slot_wal_keep_size", "S201 bridge_test", "S204 alpha", "S204 zeta")
        r.count(Severity.ERROR) shouldBe 3
    }

    @Test
    fun `slot rows carry role, behind and retention`() {
        val r = check(snapshot(slots = listOf(slot(HealthFixtures.SLOT), slot("rh_spring")), current = "3/1B000000"))
        val bridge = r.slots.first { it.role == SlotRole.BRIDGE }
        bridge.behind shouldBe (16L shl 20)
        bridge.retention!!.retained.bytes shouldBe (17L shl 20)
        r.slots.first { it.state.name == "rh_spring" }.role shouldBe SlotRole.REHEARSAL
    }

    @Test
    fun `checking twice gives the same report`() {
        val health = SourceHealth(HealthFixtures.SLOT, HealthFixtures.PUBLICATION)
        val snap = snapshot(settings = settings(keep = null))
        health.check(snap, refs("widgets" to "app.widgets")).findings shouldBe health.check(snap, refs("widgets" to "app.widgets")).findings
    }
}
