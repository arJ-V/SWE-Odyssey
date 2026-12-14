package com.fernbrook.cdc.testkit

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.SourceTransaction
import com.fernbrook.cdc.core.TransactionAssembler
import java.time.Duration
import java.time.Instant

/** One message of a simulated stream: the WAL position it was sent at, and its pgoutput bytes. */
class StreamMessage(val lsn: Lsn, val bytes: ByteArray) {
    val kind: Char get() = bytes[0].toInt().toChar()

    override fun equals(other: Any?): Boolean = other is StreamMessage && other.lsn == lsn && other.bytes.contentEquals(bytes)
    override fun hashCode(): Int = 31 * lsn.hashCode() + bytes.contentHashCode()
    override fun toString(): String = "$kind@$lsn(${bytes.size} bytes)"
}

/** A transaction the simulator committed: its identity, positions and commit time. */
data class SimulatedTransaction(val xid: Int, val commitLsn: Lsn, val endLsn: Lsn, val commitTime: Instant, val changes: Int)

/**
 * A logical replication stream of the fixture tables (or tables a test defines), built message by
 * message with [PgOutputBuilder], the way a pgoutput walsender sends it:
 *
 * - every transaction is Begin, its changes, Commit; Begin's final LSN is the Commit's LSN, and the
 *   transaction's position (what a slot confirms) is the Commit's end LSN;
 * - a Relation message goes before the first change of a table in a session, and again before the
 *   next change after the table's shape changed ([alter]); a new session ([restart], [resume])
 *   describes every table again;
 * - positions only grow, and WAL the slot's publication does not carry ([skip]) moves them on
 *   without a message.
 *
 * Changes carry cell text as the source prints it; a column a row leaves out is NULL, and
 * [UNCHANGED] is the cell of a TOASTed value the source did not resend.
 *
 * ```
 * val sim = StreamSimulator()
 * sim.transaction { insert("invoices", rows.row("invoices", 1)) }
 * sim.transaction { update("invoices", rows.version("invoices", 1, 1)) }
 * val txs = sim.decoded()            // SourceTransactions, as the bridge's assembler builds them
 * val again = sim.decoded(after = txs[0].endLsn)   // a new session resuming after the first
 * ```
 */
class StreamSimulator(
    private val schema: ShopSchema = ShopSchema.load(),
    start: Lsn = Lsn(0x2_A000_0000L),
    clock: Instant = Instant.parse("2025-03-03T12:00:00Z"),
    private val tick: Duration = Duration.ofSeconds(1),
    firstXid: Int = 7_000,
) {
    internal sealed interface Item {
        val bytes: ByteArray
        val lsn: Lsn
    }

    internal class Change(val relationId: Int, val shape: FixtureTable, override val bytes: ByteArray, override val lsn: Lsn) : Item
    internal class Plain(override val bytes: ByteArray, override val lsn: Lsn, val relations: List<Pair<Int, FixtureTable>> = emptyList()) : Item

    private class Recorded(val tx: SimulatedTransaction, val begin: StreamMessage, val items: List<Item>, val commit: StreamMessage, val newSession: Boolean)

    private var cursor: Lsn = start
    private var now: Instant = clock
    private var xid = firstXid
    private var nextRelationId = 16_400
    private val shapes = LinkedHashMap<String, FixtureTable>()
    private val relationIds = HashMap<String, Int>()
    private val recorded = ArrayList<Recorded>()
    private var restartPending = false

    /** The position after everything written so far. */
    val position: Lsn get() = cursor

    val transactions: List<SimulatedTransaction> get() = recorded.map { it.tx }

    /** Makes [table] known under its qualified name and its bare name; fixture tables are known already. */
    fun define(table: FixtureTable): StreamSimulator = apply {
        require(table.qualifiedName !in shapes || shapes[table.qualifiedName] == table) {
            "${table.qualifiedName} is defined already; use alter() to change its shape"
        }
        shapes[table.qualifiedName] = table
    }

    /** The relation id the source uses for [table] (its OID; stable for the table's life). */
    fun relationId(table: String): Int = relationIds.getOrPut(shape(table).qualifiedName) { nextRelationId++ }

    /** A new shape for an existing table: the next change of it is preceded by a Relation message. */
    fun alter(table: FixtureTable): StreamSimulator = apply {
        val old = shape(table.qualifiedName)
        require(old.key == table.key) { "${table.qualifiedName}: alter() keeps the key (${old.key})" }
        shapes[table.qualifiedName] = table
    }

    /** The walsender restarts (the bridge reconnected): the next transaction starts a new session. */
    fun restart(): StreamSimulator = apply { restartPending = true }

    /** WAL that carries nothing for the publication (another database, a vacuum, a checkpoint). */
    fun skip(bytes: Long): StreamSimulator = apply { cursor = Lsn(cursor.value + bytes) }

    /** Commits one transaction of the changes [block] makes. */
    fun transaction(block: Tx.() -> Unit): SimulatedTransaction {
        val tx = Tx(cursor)
        tx.block()
        require(tx.items.isNotEmpty()) { "an empty transaction sends nothing; use skip() for WAL without changes" }
        val commitLsn = tx.position
        val endLsn = Lsn(commitLsn.value + COMMIT_RECORD)
        val micros = Duration.between(PG_EPOCH, now).toNanos() / 1000
        val thisXid = xid++
        val begin = StreamMessage(tx.first, PgOutputBuilder().begin(commitLsn.value, micros, thisXid).build())
        val commit = StreamMessage(commitLsn, PgOutputBuilder().commit(commitLsn.value, endLsn.value, micros).build())
        val done = SimulatedTransaction(thisXid, commitLsn, endLsn, now, tx.items.count { it is Change })
        recorded += Recorded(done, begin, tx.items.toList(), commit, newSession = restartPending || recorded.isEmpty())
        restartPending = false
        cursor = Lsn(endLsn.value + RECORD_GAP)
        now = now.plus(tick)
        return done
    }

    /**
     * The messages as they were sent: one session from the first transaction, and a new one after
     * every [restart].
     */
    fun stream(): List<StreamMessage> = render(recorded, sessionStarts = recorded.map { it.newSession })

    /**
     * What a new session started from a slot confirmed at [after] sends: every transaction whose
     * position is beyond it, with every table described again.
     */
    fun resume(after: Lsn): List<StreamMessage> {
        val todo = recorded.filter { it.tx.endLsn > after }
        return render(todo, sessionStarts = todo.indices.map { it == 0 })
    }

    /** [stream] (or [resume] after [after]) decoded and assembled as the bridge does. */
    fun decoded(after: Lsn? = null): List<SourceTransaction> {
        val assembler = TransactionAssembler()
        return (if (after == null) stream() else resume(after)).mapNotNull { assembler.accept(PgOutputDecoder.decode(it.bytes)) }
    }

    private fun render(todo: List<Recorded>, sessionStarts: List<Boolean>): List<StreamMessage> {
        val out = ArrayList<StreamMessage>()
        val described = HashMap<Int, FixtureTable>()
        for ((i, r) in todo.withIndex()) {
            if (sessionStarts[i]) described.clear()
            out += r.begin
            for (item in r.items) {
                val needed = when (item) {
                    is Change -> listOf(item.relationId to item.shape)
                    is Plain -> item.relations
                }
                for ((id, shape) in needed) {
                    if (described[id] != shape) {
                        out += StreamMessage(item.lsn, relationMessage(id, shape))
                        described[id] = shape
                    }
                }
                out += StreamMessage(item.lsn, item.bytes)
            }
            out += r.commit
        }
        return out
    }

    private fun relationMessage(id: Int, shape: FixtureTable): ByteArray =
        PgOutputBuilder().relation(id, shape.schema, shape.name, 'd', shape.relationColumns, shape.key.toSet()).build()

    private fun shape(table: String): FixtureTable =
        shapes[table] ?: shapes.values.firstOrNull { it.name == table }
            ?: (schema.forSource(table) ?: schema.tables.firstOrNull { it.name == table })?.also { shapes[it.qualifiedName] = it }
            ?: throw IllegalArgumentException("no table $table: define() it, or use a fixture table")

    /** The changes of one transaction. Positions grow by each change's size, as WAL records do. */
    inner class Tx internal constructor(internal val first: Lsn) {
        internal val items = ArrayList<Item>()
        internal var position: Lsn = Lsn(first.value + BEGIN_GAP)
            private set

        private fun advance(bytes: ByteArray): Lsn {
            val at = position
            position = Lsn(position.value + RECORD_HEADER + bytes.size + (8 - bytes.size % 8) % 8)
            return at
        }

        private fun cells(shape: FixtureTable, row: Map<String, Any?>): List<Any?> {
            val unknown = row.keys.filter { it !in shape.columnNames }
            require(unknown.isEmpty()) { "${shape.qualifiedName} has no column(s) $unknown" }
            return shape.columns.map { c -> row[c.name].let { if (it === UNCHANGED) PgOutputBuilder.UNCHANGED else it } }
        }

        private fun change(table: String, build: (Int, FixtureTable) -> PgOutputBuilder) {
            val shape = shape(table)
            val id = relationId(shape.qualifiedName)
            val bytes = build(id, shape).build()
            items += Change(id, shape, bytes, advance(bytes))
        }

        fun insert(table: String, row: Map<String, Any?>) = change(table) { id, s -> PgOutputBuilder().insert(id, cells(s, row)) }

        /** An update; with [oldKey], the key changed and the source sends the old key (`K`). */
        fun update(table: String, row: Map<String, Any?>, oldKey: Map<String, Any?>? = null) = change(table) { id, s ->
            val old = oldKey?.let { k ->
                require(k.keys == s.key.toSet()) { "${s.qualifiedName}: an old key has exactly the key columns ${s.key}" }
                cells(s, k)
            }
            PgOutputBuilder().update(id, cells(s, row), old, 'K')
        }

        /** An update under REPLICA IDENTITY FULL: the whole old row goes with it (`O`). */
        fun updateFull(table: String, row: Map<String, Any?>, old: Map<String, Any?>) = change(table) { id, s ->
            PgOutputBuilder().update(id, cells(s, row), cells(s, old), 'O')
        }

        /** A delete: the key columns of the row, every other cell NULL (`K`). */
        fun delete(table: String, key: Map<String, Any?>) = change(table) { id, s ->
            require(s.key.all { it in key }) { "${s.qualifiedName}: a delete needs the key columns ${s.key}" }
            PgOutputBuilder().delete(id, cells(s, key.filterKeys { it in s.key }), 'K')
        }

        /** TRUNCATE of [tables] in one statement; [options] bit 1 is CASCADE, bit 2 RESTART IDENTITY. */
        fun truncate(vararg tables: String, options: Int = 0) {
            val described = tables.map { t -> shape(t).let { relationId(it.qualifiedName) to it } }
            val bytes = PgOutputBuilder().truncate(options, *described.map { it.first }.toIntArray()).build()
            items += Plain(bytes, advance(bytes), described)
        }

        /** The transaction was replayed from another node (an Origin message before its changes). */
        fun origin(name: String) {
            val bytes = PgOutputBuilder().origin(first.value, name).build()
            items += Plain(bytes, advance(bytes))
        }
    }

    companion object {
        /** The cell of a TOASTed value the source did not resend (`u`). */
        val UNCHANGED: Any = object {
            override fun toString() = "(unchanged)"
        }

        private val PG_EPOCH: Instant = Instant.parse("2000-01-01T00:00:00Z")
        private const val BEGIN_GAP = 0x28L
        private const val RECORD_HEADER = 0x40L
        private const val COMMIT_RECORD = 0x30L
        private const val RECORD_GAP = 0x18L
    }
}
