package com.fernbrook.cdc.source

import com.fernbrook.cdc.testkit.ScratchDatabase
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.collections.shouldNotContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterAll
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.BeforeAll
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestInstance

/**
 * The health report and `describe --json` against a real catalog: a scratch database with one
 * table of each identity shape the checks know, a publication over some of them, and a
 * temporary slot as the bridge's slot. Skips without PGHOST (testkit's [ScratchDatabase]).
 */
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class SourceHealthIntegrationTest {
    private var scratch: ScratchDatabase? = null
    private lateinit var slot: String
    private val publication = "cdc_scratch_pub"

    private val refs = listOf(
        PolicyTableRef("widgets", "app.widgets", listOf("id")),
        PolicyTableRef("parts", "app.parts", listOf("widget_id", "part_no")),
        PolicyTableRef("labels", "app.labels", listOf("id")),
        PolicyTableRef("events", "app.events", listOf("id", "at")),
        PolicyTableRef("notes", "app.notes", listOf("id")),
        PolicyTableRef("ghost", "app.ghost", listOf("id")),
    )

    @BeforeAll
    fun up() {
        val s = ScratchDatabase.openOrNull()
        assumeTrue(s != null, "no dev cluster (PGHOST) or the role cannot create databases")
        scratch = s!!
        s.sql(
            "CREATE SCHEMA app",
            "CREATE TABLE app.widgets (id bigint PRIMARY KEY, name text NOT NULL, price numeric(10,2))",
            "CREATE TABLE app.parts (widget_id bigint NOT NULL, part_no int NOT NULL, qty int, note text)",
            "CREATE UNIQUE INDEX parts_uk ON app.parts (widget_id, part_no)",
            "CREATE UNIQUE INDEX parts_note_uk ON app.parts (note)",
            "CREATE TABLE app.labels (id int PRIMARY KEY, label text)",
            "ALTER TABLE app.labels REPLICA IDENTITY NOTHING",
            "CREATE TABLE app.events (id bigint NOT NULL, at date NOT NULL, kind text, PRIMARY KEY (id, at)) PARTITION BY RANGE (at)",
            "CREATE TABLE app.events_2025_01 PARTITION OF app.events FOR VALUES FROM ('2025-01-01') TO ('2025-02-01')",
            "CREATE TABLE app.events_2025_02 PARTITION OF app.events FOR VALUES FROM ('2025-02-01') TO ('2025-03-01')",
            "CREATE TABLE app.notes (id int PRIMARY KEY, body text)",
            "ALTER TABLE app.notes REPLICA IDENTITY FULL",
            "CREATE TABLE app.extra (id int PRIMARY KEY)",
            "CREATE PUBLICATION $publication FOR TABLE app.widgets (id, name), app.parts, app.events, app.notes, app.extra " +
                "WITH (publish = 'insert, update')",
        )
        slot = s.name + "_slot"
        s.temporarySlot(slot)
    }

    @AfterAll
    fun down() {
        scratch?.close()
    }

    private fun report(): HealthReport {
        val source = scratch!!.source
        val snapshot = SourceSnapshotReader(source).read(publication, refs.map { it.source })
        return SourceHealth(slot, publication).check(snapshot, refs)
    }

    @Test
    fun `the snapshot reads settings, the publication and every identity`() {
        val snap = SourceSnapshotReader(scratch!!.source).read(publication, refs.map { it.source }, schema = "app")
        snap.database shouldBe scratch!!.name
        snap.settings.logical shouldBe true
        snap.publications shouldContain publication
        val p = snap.publication!!
        p.publish shouldContainExactly listOf("insert", "update")
        p.viaRoot shouldBe false
        p.member("app.widgets")!!.columns shouldContainExactly listOf("id", "name")
        p.effective shouldContain "app.events_2025_01"
        p.rootOf("app.events_2025_02") shouldBe "app.events"
        snap.identity("app.ghost") shouldBe null
        snap.identity("app.extra") shouldNotBe null
        snap.identity("app.labels")!!.mode shouldBe IdentityMode.NOTHING
        snap.identity("app.notes")!!.mode shouldBe IdentityMode.FULL
        snap.identity("app.events")!!.leaves.map { it.relation } shouldContainExactly listOf("app.events_2025_01", "app.events_2025_02")
        val parts = snap.identity("app.parts")!!
        parts.primaryKey shouldBe null
        parts.eligibleKeys.map { it.name } shouldContainExactly listOf("parts_uk")
        parts.uniqueIndexes.first { it.name == "parts_note_uk" }.refusals() shouldContainExactly listOf("over a nullable column")
    }

    @Test
    fun `the report finds each shape's problem`() {
        val r = report()
        val byCode = r.findings.groupBy({ it.code }, { it.subject })
        byCode["S401"] shouldBe listOf("app.parts")
        byCode["S402"] shouldBe listOf("app.labels")
        byCode["S302"] shouldBe listOf("app.labels (labels)")
        byCode["S303"] shouldBe listOf("app.extra")
        byCode["S304"] shouldBe listOf("app.events (events)")
        byCode["S306"] shouldBe listOf("app.widgets (widgets)")
        byCode["S308"] shouldBe listOf("app.ghost (ghost)")
        byCode["S405"] shouldBe listOf("app.notes")
        byCode["S210"] shouldBe listOf(slot)
        // S211 notes every temporary slot in the cluster: other modules' integration tests hold
        // theirs while Gradle runs test tasks in parallel
        byCode["S211"]!! shouldContain slot
        r.codes() shouldNotContain "S201"
        r.codes() shouldNotContain "S203"
        r.exitCode() shouldBe 1
    }

    @Test
    fun `the bridge's slot reads as a temporary pgoutput slot in the scratch database`() {
        val row = report().slots.first { it.state.name == slot }
        row.role shouldBe SlotRole.BRIDGE
        row.state.plugin shouldBe "pgoutput"
        row.state.database shouldBe scratch!!.name
        row.state.temporary shouldBe true
        row.state.active shouldBe true
        row.behind shouldNotBe null
    }

    @Test
    fun `text and json render from the live report`() {
        val r = report()
        HealthText.render(r) shouldContain "publication $publication (owner "
        HealthJson.render(r) shouldContain "\"name\": \"$slot\""
    }

    @Test
    fun `describe json reads identity and publications`() {
        val d = SourceDescriber(scratch!!.source).describe("app.events")
        d.info.kind shouldBe "partitioned table"
        d.publications shouldContainExactly listOf(publication)
        d.identity!!.oldKeyColumns shouldContainExactly listOf("id", "at")
        val json = RelationJson.render(SourceDescriber(scratch!!.source).describe("app.parts"))
        json shouldContain "\"refuses_update_and_delete\": true"
        json shouldContain "\"index\": \"parts_uk\""
    }

    private fun HealthReport.codes() = findings.map { it.code }
}
