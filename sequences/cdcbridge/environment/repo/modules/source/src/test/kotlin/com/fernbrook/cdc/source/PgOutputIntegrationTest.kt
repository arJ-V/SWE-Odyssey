package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.BeginMessage
import com.fernbrook.cdc.core.Cell
import com.fernbrook.cdc.core.CommitMessage
import com.fernbrook.cdc.core.DeleteMessage
import com.fernbrook.cdc.core.InsertMessage
import com.fernbrook.cdc.core.PgMessage
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.RelationMessage
import com.fernbrook.cdc.core.TransactionAssembler
import com.fernbrook.cdc.core.TruncateMessage
import com.fernbrook.cdc.core.TupleData
import com.fernbrook.cdc.core.TypeModifiers
import com.fernbrook.cdc.core.UpdateMessage
import com.fernbrook.cdc.testkit.PgOutputBuilder
import com.fernbrook.cdc.testkit.ScratchDatabase
import com.fernbrook.cdc.testkit.ShopRows
import com.fernbrook.cdc.testkit.ShopSchema
import com.fernbrook.cdc.testkit.StreamMessage
import io.kotest.matchers.collections.shouldHaveSize
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.AfterAll
import org.junit.jupiter.api.BeforeAll
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestInstance

/**
 * Real pgoutput from the dev cluster: the fixture schema in a scratch database, a publication over
 * it, and a temporary slot read with the peek function (nothing consumes it). The decoder must take
 * every message whole (its exact-length check), and testkit's builder must write the very bytes
 * Postgres writes for the same content, so the simulated streams the other modules test with are
 * streams a source sends. Also: the fixture's types are the catalog's.
 *
 * Skips without PGHOST or CREATEDB ([ScratchDatabase]).
 */
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class PgOutputIntegrationTest {
    private val shop = ShopSchema.load()
    private val rows = ShopRows(shop)
    private val publication = "cdc_scratch_pub"
    private lateinit var db: ScratchDatabase
    private lateinit var slot: String
    private lateinit var messages: List<StreamMessage>

    @BeforeAll
    fun up() {
        db = ScratchDatabase.openOrSkip()
        db.createShop(shop)
        db.publication(publication, shop.tables.map { it.qualifiedName })
        slot = db.name + "_slot"
        db.temporarySlot(slot)
        db.insert(shop.table("invoices"), rows.rows("invoices", 1L..3L))
        db.insert(shop.table("support_tickets"), rows.rows("support_tickets", 1L..2L))
        db.update(shop.table("invoices"), rows.version("invoices", 2, 1))
        db.transaction(
            "INSERT INTO app.price_lists (id, product_id, region, price) VALUES (1, 4, 'north', 12.40), (2, 4, 'south', 12.90)",
            "UPDATE app.price_lists SET id = 3 WHERE id = 2",
            "DELETE FROM app.price_lists WHERE id = 1",
        )
        db.sql("TRUNCATE app.refunds, app.payments")
        messages = db.peek(slot, publication)
    }

    @AfterAll
    fun down() {
        if (::db.isInitialized) db.close()
    }

    private fun decoded(): List<PgMessage> = messages.map { PgOutputDecoder.decode(it.bytes) }

    /** [cells] as PgOutputBuilder takes them. */
    private fun cells(tuple: TupleData): List<Any?> = tuple.cells.map { c ->
        when (c) {
            Cell.Null -> null
            Cell.Unchanged -> PgOutputBuilder.UNCHANGED
            is Cell.Text -> c.text
            is Cell.Binary -> throw AssertionError("binary cell in a protocol 1 text stream")
        }
    }

    @Test
    fun `every message decodes whole and the transactions assemble`() {
        val kinds = messages.map { it.kind }.toSet()
        kinds shouldBe setOf('B', 'R', 'I', 'U', 'D', 'T', 'C')
        decoded() shouldHaveSize messages.size
        val txs = TransactionAssembler().let { asm -> decoded().mapNotNull { asm.accept(it) } }
        txs shouldHaveSize 5
        txs.map { it.endLsn }.zipWithNext().all { (a, b) -> a < b } shouldBe true
        txs.map { it.changes.size } shouldBe listOf(3, 2, 1, 4, 2)
        txs[2].changes.single().newValues!!["status"] shouldBe rows.version("invoices", 2, 1)["status"]
    }

    @Test
    fun `testkit's builder writes the bytes Postgres writes`() {
        val relations = HashMap<Int, RelationMessage>()
        for ((m, raw) in decoded().zip(messages)) {
            val rebuilt: ByteArray = when (m) {
                is RelationMessage -> {
                    relations[m.relationId] = m
                    PgOutputBuilder().relation(m.relationId, m.namespace, m.name, m.replicaIdentity,
                        m.columns.map { Triple(it.name, it.typeOid, it.typmod) }, m.identityColumns.toSet()).build()
                }
                is InsertMessage -> PgOutputBuilder().insert(m.relationId, cells(m.newTuple)).build()
                is UpdateMessage -> PgOutputBuilder().update(m.relationId, cells(m.newTuple), m.oldTuple?.let { cells(it) }, m.oldKind ?: 'O').build()
                is DeleteMessage -> PgOutputBuilder().delete(m.relationId, cells(m.oldTuple), m.oldKind).build()
                is TruncateMessage -> PgOutputBuilder().truncate(m.options, *m.relationIds.toIntArray()).build()
                is BeginMessage, is CommitMessage -> continue
                else -> throw AssertionError("unexpected message $m")
            }
            if (!rebuilt.contentEquals(raw.bytes)) throw AssertionError("${raw.kind} at ${raw.lsn}: builder bytes differ from the source's")
        }
        relations.values.map { it.name }.toSet() shouldBe setOf("invoices", "support_tickets", "price_lists", "refunds", "payments")
    }

    @Test
    fun `Relation messages are the fixture's tables`() {
        for (r in decoded().filterIsInstance<RelationMessage>()) {
            val t = shop.table(r.qualifiedName)
            r.replicaIdentity shouldBe 'd'
            r shouldBe t.relation(r.relationId)
        }
    }

    @Test
    fun `old tuples carry the key, and only the key`() {
        val update = decoded().filterIsInstance<UpdateMessage>().first { it.oldTuple != null }
        update.oldKind shouldBe 'K'
        update.oldTuple!!.cells.filterIsInstance<Cell.Text>().map { it.text } shouldBe listOf("2")
        val delete = decoded().filterIsInstance<DeleteMessage>().single()
        delete.oldKind shouldBe 'K'
        delete.oldTuple.cells.filterIsInstance<Cell.Text>().map { it.text } shouldBe listOf("1")
        decoded().filterIsInstance<TruncateMessage>().single().relationIds shouldHaveSize 2
    }

    @Test
    fun `the fixture's column types are the catalog's`() {
        val inspector = SourceInspector(db.source)
        for (t in shop.tables) {
            val info = inspector.describe(t.qualifiedName)
            info.primaryKey shouldBe t.key
            info.replicaIdentity shouldBe "default"
            info.columns.map { Triple(it.name, it.typeOid, it.typmod) } shouldBe t.relationColumns
            info.columns.map { it.type } shouldBe t.columns.map { TypeModifiers.format(it.typeOid, it.typmod) }
        }
    }

    @Test
    fun `the scratch database is the only one the test made`() {
        ScratchDatabase.existing(db.source).contains(db.name) shouldBe true
        db.source.use { c -> c.rows("SELECT current_database() AS d").single()["d"] } shouldBe db.name
    }
}
