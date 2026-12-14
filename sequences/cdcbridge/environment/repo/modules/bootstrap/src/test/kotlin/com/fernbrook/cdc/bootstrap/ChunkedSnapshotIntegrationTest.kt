package com.fernbrook.cdc.bootstrap

import com.fernbrook.cdc.core.ChangeOp
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.policy.ColumnDecisions
import com.fernbrook.cdc.policy.TableEntry
import com.fernbrook.cdc.policy.TablePolicy
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.testkit.ScratchDatabase
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterAll
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.BeforeAll
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestInstance

/**
 * The chunked reader against the whole-table reader on a scratch database: the same rows with the
 * same values, each once, and the same position for every change, in the key's order, for a composite key over several types, a
 * filtered read, a partitioned table and a chunk size that divides the table exactly.
 *
 * Runs where the dev cluster is reachable (PGHOST) and the role may create databases; skips
 * otherwise. The scratch database (testkit's `ScratchDatabase`) is dropped WITH FORCE afterwards.
 */
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class ChunkedSnapshotIntegrationTest {
    private var scratch: ScratchDatabase? = null
    private lateinit var source: Source

    @BeforeAll
    fun createDatabase() {
        val db = ScratchDatabase.openOrNull() ?: return
        scratch = db
        source = db.source
        db.sql(
            "CREATE SCHEMA app",
            "CREATE TABLE app.lines (order_id bigint NOT NULL, line_no integer NOT NULL, sku text NOT NULL, " +
                "qty integer, amount numeric(12,2), placed_at timestamptz, note text, PRIMARY KEY (order_id, line_no))",
            "INSERT INTO app.lines SELECT o, l, 'SKU-' || ((o * 7 + l) % 97), (o + l) % 5, ((o * 13 + l) % 10000) / 100.0, " +
                "timestamptz '2025-02-01 00:00:00+00' + (o || ' minutes')::interval, CASE WHEN l = 2 THEN NULL ELSE 'n' || o END " +
                "FROM generate_series(1, 431) o, generate_series(1, 3) l",
            "CREATE TABLE app.events (region text NOT NULL, id bigint NOT NULL, kind text, PRIMARY KEY (region, id)) PARTITION BY LIST (region)",
            "CREATE TABLE app.events_north PARTITION OF app.events FOR VALUES IN ('north')",
            "CREATE TABLE app.events_south PARTITION OF app.events FOR VALUES IN ('south')",
            "INSERT INTO app.events SELECT CASE WHEN i % 3 = 0 THEN 'north' ELSE 'south' END, i, 'k' || (i % 4) FROM generate_series(1, 250) i",
            "CREATE TABLE app.loose (id bigint, v text)",
            "INSERT INTO app.loose VALUES (1, 'a')",
            "ANALYZE app.lines",
        )
    }

    @AfterAll
    fun dropDatabase() {
        scratch?.close()
    }

    private fun policy(name: String, source: String, key: List<String>, allow: List<String>) =
        TablePolicy(name, TableEntry(source = source, key = key, columns = ColumnDecisions(allow = allow)))

    private val lines = policy("lines", "app.lines", listOf("order_id", "line_no"), listOf("order_id", "line_no", "sku", "qty", "amount", "placed_at", "note"))
    private val events = policy("events", "app.events", listOf("region", "id"), listOf("region", "id", "kind"))

    private data class Read(val rows: List<Map<String, Any?>>, val positions: Set<Lsn>, val snapshot: SnapshotReader.Snapshot)

    private fun whole(t: TablePolicy, where: String? = null): Read {
        val rows = ArrayList<Map<String, Any?>>()
        val positions = HashSet<Lsn>()
        val s = SnapshotReader(source).read(t, where) { change, lsn ->
            change.op shouldBe ChangeOp.SNAPSHOT
            rows += change.newValues!!
            positions += lsn
        }
        return Read(rows, positions, s)
    }

    private fun chunked(t: TablePolicy, chunk: Int, where: String? = null, progress: SnapshotProgress.Listener? = null): Read {
        val rows = ArrayList<Map<String, Any?>>()
        val positions = HashSet<Lsn>()
        val s = ChunkedSnapshotReader(source, chunk, progress).read(t, where) { change, lsn ->
            change.op shouldBe ChangeOp.SNAPSHOT
            rows += change.newValues!!
            positions += lsn
        }
        return Read(rows, positions, s)
    }

    private fun assumeDatabase() = assumeTrue(scratch != null, "no scratch database (PGHOST unset or no CREATEDB)")

    /**
     * The same rows, each once. Not the same order: the whole read sorts its keys as text (its
     * ORDER BY names the select list's text columns), the chunked read by the key's type.
     */
    private fun sameAs(a: Read, b: Read) {
        b.rows.size shouldBe a.rows.size
        b.rows.toSet().size shouldBe b.rows.size
        // Plain equality: kotest's set matcher compares element by element, quadratic on maps.
        (b.rows.toSet() == a.rows.toSet()) shouldBe true
        b.snapshot.rows shouldBe a.snapshot.rows
        a.positions shouldBe setOf(a.snapshot.lsn)
        b.positions shouldBe setOf(b.snapshot.lsn)
        // Two snapshots taken one after the other with no write between them: the chunked one is
        // at or after the whole one, and nothing was written in between, so at the same place
        // unless the cluster wrote WAL of its own (a checkpoint) meanwhile.
        (b.snapshot.lsn >= a.snapshot.lsn) shouldBe true
    }

    @Test
    fun `a composite key read in chunks gives the whole read's rows`() {
        assumeDatabase()
        val a = whole(lines)
        a.snapshot.rows shouldBe 1293
        val seen = ArrayList<SnapshotProgress>()
        val b = chunked(lines, 100) { seen += it }
        sameAs(a, b)
        seen.size shouldBe 13
        seen.last().done shouldBe true
        seen.last().rows shouldBe 1293
        seen.last().estimate shouldBe 1293
        seen.dropLast(1).none { it.done } shouldBe true
        val keys = b.rows.map { (it["order_id"] as Long) to (it["line_no"] as Number).toInt() }
        (keys == keys.sortedWith(compareBy({ it.first }, { it.second }))) shouldBe true
    }

    @Test
    fun `a chunk size that divides the table ends with an empty chunk`() {
        assumeDatabase()
        val seen = ArrayList<SnapshotProgress>()
        val b = chunked(lines, 431, progress = { seen += it })
        sameAs(whole(lines), b)
        seen.map { it.rows } shouldBe listOf(431L, 862L, 1293L, 1293L)
    }

    @Test
    fun `a filtered read keeps its filter in every chunk`() {
        assumeDatabase()
        val where = "qty = 2 OR note IS NULL"
        sameAs(whole(lines, where), chunked(lines, 37, where))
    }

    @Test
    fun `a partitioned table is read through its root`() {
        assumeDatabase()
        val a = whole(events)
        a.snapshot.rows shouldBe 250
        sameAs(a, chunked(events, 30))
    }

    @Test
    fun `a key with a nullable column is refused before anything is read`() {
        assumeDatabase()
        val loose = policy("loose", "app.loose", listOf("id"), listOf("id", "v"))
        shouldThrow<IllegalArgumentException> { chunked(loose, 10) }.message shouldContain "nullable"
    }
}
