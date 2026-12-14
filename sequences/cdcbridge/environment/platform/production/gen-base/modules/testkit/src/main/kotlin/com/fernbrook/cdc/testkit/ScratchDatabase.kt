package com.fernbrook.cdc.testkit

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.SourceConfig
import com.fernbrook.cdc.source.rows
import org.junit.jupiter.api.Assumptions
import java.sql.Connection
import java.sql.SQLException
import java.util.UUID

/**
 * A scratch database in the dev cluster, for tests that need a real catalog or a real stream:
 * created with a random name (`cdc_scratch_<hex>`), filled by the test, dropped WITH FORCE by
 * [close]. The tree's integration tests use it and nothing else; they never touch the cluster's
 * other databases.
 *
 * Slots a test needs are temporary slots ([temporarySlot]): each belongs to a session of its own,
 * held open until [close], and disappears with that session, even when the test JVM is killed, so
 * no slot is left retaining WAL for the cluster (runbook `slot-hygiene.md`). A temporary slot can
 * be read only by the session holding it, so [peek] reads through that session.
 *
 * Integration tests skip themselves when PGHOST is not set or the role cannot create databases
 * (the root build script's convention): [openOrNull] returns null then, and [openOrSkip] aborts
 * the calling test (or, from a `@BeforeAll`, the class) as skipped.
 */
class ScratchDatabase private constructor(private val admin: Source, val name: String) : AutoCloseable {
    /** The scratch database, as a source: `Source` API, the dev cluster's role. */
    val source: Source = Source(admin.config.forDatabase(name))
    private val slots = LinkedHashMap<String, Connection>()

    /** Runs each statement, in order, on one connection (autocommit). */
    fun sql(vararg statements: String) {
        source.use { c -> c.createStatement().use { st -> statements.forEach { st.execute(it) } } }
    }

    /** Runs [statements] in one transaction: a single commit, so a single transaction in the stream. */
    fun transaction(vararg statements: String) {
        source.use { c ->
            c.autoCommit = false
            try {
                c.createStatement().use { st -> statements.forEach { st.execute(it) } }
                c.commit()
            } catch (e: SQLException) {
                c.rollback()
                throw e
            }
        }
    }

    /** The fixture schema's tables ([ShopSchema], `testkit/shop-schema.sql`), empty. */
    fun createShop(schema: ShopSchema = ShopSchema.load()): ShopSchema {
        sql(*com.fernbrook.cdc.warehouse.SqlScript.split(schema.sql).toTypedArray())
        return schema
    }

    /**
     * Inserts [rows] (column to text, as [ShopRows] makes them) into [table] in one transaction;
     * each text is cast to its column's type by the database, as `COPY` would read it.
     */
    fun insert(table: FixtureTable, rows: List<Map<String, String?>>) {
        if (rows.isEmpty()) return
        val columns = table.columns
        val sql = "INSERT INTO ${table.qualifiedName} (${columns.joinToString(", ") { it.name }}) VALUES (" +
            columns.joinToString(", ") { "CAST(? AS ${it.type})" } + ")"
        source.use { c ->
            c.autoCommit = false
            c.prepareStatement(sql).use { st ->
                for (row in rows) {
                    columns.forEachIndexed { i, col -> st.setString(i + 1, row[col.name]) }
                    st.addBatch()
                }
                st.executeBatch()
            }
            c.commit()
        }
    }

    /** Updates the row with [row]'s key to [row]'s other values, in one transaction. */
    fun update(table: FixtureTable, row: Map<String, String?>) {
        val set = table.columns.filter { it.name !in table.key && it.name in row }
        require(set.isNotEmpty()) { "${table.qualifiedName}: nothing to update" }
        val sql = "UPDATE ${table.qualifiedName} SET " + set.joinToString(", ") { "${it.name} = CAST(? AS ${it.type})" } +
            " WHERE " + table.key.joinToString(" AND ") { "${it} = CAST(? AS ${table.column(it).type})" }
        source.use { c ->
            c.prepareStatement(sql).use { st ->
                var i = 1
                for (col in set) st.setString(i++, row[col.name])
                for (k in table.key) st.setString(i++, row[k])
                check(st.executeUpdate() == 1) { "${table.qualifiedName}: no row with key ${table.key.map { row[it] }}" }
            }
        }
    }

    /** CREATE PUBLICATION over [tables] (qualified names) with the given `publish` list. */
    fun publication(publication: String, tables: List<String>, publish: String = "insert, update, delete, truncate") {
        sql("CREATE PUBLICATION $publication FOR TABLE ${tables.joinToString(", ")} WITH (publish = '$publish')")
    }

    /** The cluster's current WAL position. */
    fun currentWalLsn(): Lsn = source.currentWalLsn()

    /**
     * Creates a temporary pgoutput slot held by a session of its own, which stays open until
     * [close]. Creating a logical slot waits for transactions open in the cluster to finish, so it
     * is bounded by a statement timeout. Returns the slot's starting position.
     */
    fun temporarySlot(slot: String): Lsn {
        require(slot !in slots) { "slot $slot exists already" }
        val c = source.connect("cdc-scratch-slot")
        val at = try {
            c.createStatement().use { it.execute("SET statement_timeout = '30s'") }
            Lsn.parse(c.rows("SELECT lsn::text AS lsn FROM pg_create_logical_replication_slot(?, 'pgoutput', true)", slot).single()["lsn"]!!)
        } catch (e: SQLException) {
            c.close()
            throw e
        }
        slots[slot] = c
        return at
    }

    /**
     * The changes [slot] holds for [publication], decoded by the source into pgoutput protocol 1
     * bytes, without moving the slot (`pg_logical_slot_peek_binary_changes`, through the session
     * that holds the slot). [upto] bounds them by position.
     */
    fun peek(slot: String, publication: String, upto: Lsn? = null): List<StreamMessage> {
        val c = slots[slot] ?: throw IllegalArgumentException("no temporary slot $slot in this scratch database")
        return c.prepareStatement(
            "SELECT lsn::text, data FROM pg_logical_slot_peek_binary_changes(?, ?::pg_lsn, NULL, " +
                "'proto_version', '1', 'publication_names', ?)"
        ).use { st ->
            st.setString(1, slot)
            st.setString(2, upto?.toString())
            st.setString(3, publication)
            st.executeQuery().use { rs ->
                val out = ArrayList<StreamMessage>()
                while (rs.next()) out += StreamMessage(Lsn.parse(rs.getString(1)), rs.getBytes(2))
                out
            }
        }
    }

    /**
     * Ends the slots' sessions, waits (up to ten seconds) until the cluster no longer lists their
     * slots, so a test that runs next sees none of them, then drops the database.
     */
    override fun close() {
        slots.values.forEach { runCatching { it.close() } }
        val names = slots.keys.toList()
        slots.clear()
        val deadline = System.nanoTime() + 10_000_000_000L
        while (names.isNotEmpty() && System.nanoTime() < deadline) {
            val left = runCatching {
                admin.use { c -> c.rows("SELECT slot_name FROM pg_replication_slots").count { it["slot_name"] in names } }
            }.getOrDefault(0)
            if (left == 0) break
            Thread.sleep(50)
        }
        runCatching { admin.use { it.createStatement().use { st -> st.execute("DROP DATABASE IF EXISTS $name WITH (FORCE)") } } }
    }

    companion object {
        const val PREFIX = "cdc_scratch_"

        /** A new scratch database, or null without PGHOST or without CREATEDB. */
        fun openOrNull(env: Map<String, String> = System.getenv()): ScratchDatabase? {
            if (env["PGHOST"].isNullOrBlank()) return null
            val admin = Source(SourceConfig.load(TestRepo.root(), env))
            val name = PREFIX + UUID.randomUUID().toString().replace("-", "").take(12)
            return try {
                val created = admin.use { c ->
                    val canCreate = c.rows("SELECT rolcreatedb::text AS d FROM pg_roles WHERE rolname = current_user")
                        .firstOrNull()?.get("d") == "true"
                    if (canCreate) c.createStatement().use { it.execute("CREATE DATABASE $name") }
                    canCreate
                }
                if (created) ScratchDatabase(admin, name) else null
            } catch (e: SQLException) {
                null
            }
        }

        /** [openOrNull], or the caller is skipped with the reason. */
        fun openOrSkip(env: Map<String, String> = System.getenv()): ScratchDatabase {
            val db = openOrNull(env)
            Assumptions.assumeTrue(db != null, "no dev cluster (PGHOST unset) or the role cannot create databases")
            return db!!
        }

        /** Scratch databases that exist in the cluster now (a test's own, or ones a killed run left). */
        fun existing(source: Source): List<String> = source.use { c ->
            c.rows("SELECT datname FROM pg_database WHERE datname LIKE '${PREFIX}%' ORDER BY 1").map { it["datname"]!! }
        }
    }
}
