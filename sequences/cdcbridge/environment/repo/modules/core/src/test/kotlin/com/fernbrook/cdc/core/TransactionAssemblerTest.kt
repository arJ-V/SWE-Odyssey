package com.fernbrook.cdc.core

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldHaveSize
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test
import java.time.Instant

/**
 * The assembler between the decoder and the applier: what a sequence of pgoutput messages becomes
 * as [SourceTransaction]s. Built with [Frames]; values are integers and text only, so the tests say
 * nothing about how other types decode (the codec tests do).
 */
class TransactionAssemblerTest {
    private val two = listOf(Triple("id", PgTypes.INT8, -1), Triple("label", PgTypes.TEXT, -1))
    private val three = two + Triple("colour", PgTypes.TEXT, -1)

    private fun feed(asm: TransactionAssembler, vararg frames: ByteArray): List<SourceTransaction> =
        frames.mapNotNull { asm.accept(PgOutputDecoder.decode(it)) }

    /** Microseconds after the Postgres epoch (2000-01-01) of [at]. */
    private fun micros(at: String): Long = (Instant.parse(at).epochSecond - 946_684_800L) * 1_000_000L

    @Test
    fun `a transaction carries its commit's positions and time, and numbers its changes`() {
        val at = micros("2025-03-04T12:00:00Z")
        val txs = feed(
            TransactionAssembler(),
            Frames.begin(0x3_0000_0200L, at, 41),
            Frames.relation(7, "app", "widgets", two, setOf("id")),
            Frames.relation(8, "app", "labels", two, setOf("id")),
            Frames.insert(7, listOf("1", "a")),
            Frames.insert(8, listOf("10", "b")),
            Frames.update(7, listOf("1", "c")),
            Frames.commit(0x3_0000_0200L, 0x3_0000_0230L, at),
        )
        txs shouldHaveSize 1
        val tx = txs.single()
        tx.xid shouldBe 41
        tx.commitLsn shouldBe Lsn(0x3_0000_0200L)
        tx.endLsn shouldBe Lsn(0x3_0000_0230L)
        tx.endLsn.toString() shouldBe "3/230"
        tx.commitTime shouldBe Instant.parse("2025-03-04T12:00:00Z")
        tx.changes.map { it.seq } shouldBe listOf(0, 1, 2)
        tx.changes.map { it.table } shouldBe listOf("app.widgets", "app.labels", "app.widgets")
        tx.changes.map { it.op } shouldBe listOf(ChangeOp.INSERT, ChangeOp.INSERT, ChangeOp.UPDATE)
        tx.changes[2].newValues shouldBe mapOf("id" to 1L, "label" to "c")
        tx.changes[2].oldValues shouldBe null
    }

    @Test
    fun `a change is decoded with the shape the latest Relation message gave its table`() {
        val asm = TransactionAssembler()
        val first = feed(
            asm,
            Frames.begin(0x100, 0, 1), Frames.relation(7, "app", "widgets", two, setOf("id")),
            Frames.insert(7, listOf("1", "a")), Frames.commit(0x100, 0x130, 0),
        ).single()
        // The table gained a column: the source describes it again before the next change.
        val second = feed(
            asm,
            Frames.begin(0x200, 0, 2), Frames.relation(7, "app", "widgets", three, setOf("id")),
            Frames.insert(7, listOf("2", "b", "red")), Frames.commit(0x200, 0x230, 0),
        ).single()
        first.changes.single().newValues!!.keys shouldBe setOf("id", "label")
        second.changes.single().newValues shouldBe mapOf("id" to 2L, "label" to "b", "colour" to "red")
        second.changes.single().relation.columns.map { it.name } shouldBe listOf("id", "label", "colour")
        asm.relations.all().map { it.columns.size } shouldBe listOf(3)
    }

    @Test
    fun `relations described in one transaction stay known in the next`() {
        val asm = TransactionAssembler()
        feed(asm, Frames.begin(0x100, 0, 1), Frames.relation(7, "app", "widgets", two, setOf("id")),
            Frames.insert(7, listOf("1", "a")), Frames.commit(0x100, 0x130, 0))
        val next = feed(asm, Frames.begin(0x200, 0, 2), Frames.insert(7, listOf("2", "b")), Frames.commit(0x200, 0x230, 0))
        next.single().changes.single().newValues shouldBe mapOf("id" to 2L, "label" to "b")
    }

    @Test
    fun `a change of a relation the stream has not described is refused`() {
        val asm = TransactionAssembler()
        feed(asm, Frames.begin(0x100, 0, 1))
        shouldThrow<IllegalStateException> { feed(asm, Frames.insert(9, listOf("1", "a"))) }
            .message shouldContain "before its Relation message"
    }

    @Test
    fun `transaction boundaries are checked`() {
        val asm = TransactionAssembler()
        shouldThrow<IllegalStateException> { feed(asm, Frames.commit(0x100, 0x130, 0)) }.message shouldContain "outside"
        feed(asm, Frames.begin(0x100, 0, 1))
        asm.inTransaction shouldBe true
        shouldThrow<IllegalStateException> { feed(asm, Frames.begin(0x200, 0, 2)) }.message shouldContain "inside"
        feed(asm, Frames.commit(0x100, 0x130, 0)).single().changes shouldBe emptyList()
        asm.inTransaction shouldBe false
        shouldThrow<IllegalStateException> {
            feed(TransactionAssembler().also { it.relations.put(PgOutputDecoder.decode(Frames.relation(7, "app", "w", two, setOf("id"))) as RelationMessage) },
                Frames.insert(7, listOf("1", "a")))
        }.message shouldContain "outside a transaction"
    }

    @Test
    fun `origin and type messages are not changes`() {
        val tx = feed(
            TransactionAssembler(),
            Frames.begin(0x100, 0, 1),
            Frames.origin(0x90, "node_b"),
            Frames.type(16_500, "app", "mood"),
            Frames.relation(7, "app", "widgets", two, setOf("id")),
            Frames.insert(7, listOf("1", "a")),
            Frames.commit(0x100, 0x130, 0),
        ).single()
        tx.changes.map { it.op } shouldBe listOf(ChangeOp.INSERT)
    }

    @Test
    fun `a truncate is one change per relation it names, without values`() {
        val tx = feed(
            TransactionAssembler(),
            Frames.begin(0x100, 0, 1),
            Frames.relation(7, "app", "widgets", two, setOf("id")),
            Frames.relation(8, "app", "labels", two, setOf("id")),
            Frames.truncate(1, 7, 8),
            Frames.commit(0x100, 0x130, 0),
        ).single()
        tx.changes.map { it.table to it.op } shouldBe listOf("app.widgets" to ChangeOp.TRUNCATE, "app.labels" to ChangeOp.TRUNCATE)
        tx.changes.map { it.seq } shouldBe listOf(0, 1)
        tx.changes.all { it.newValues == null && it.oldValues == null } shouldBe true
    }

    @Test
    fun `old tuples come through as the source sent them`() {
        val tx = feed(
            TransactionAssembler(),
            Frames.begin(0x100, 0, 1),
            Frames.relation(7, "app", "widgets", two, setOf("id")),
            Frames.relation(8, "app", "notes", two, setOf("id", "label"), identity = 'f'),
            // the key changed: the old key, other cells NULL
            Frames.update(7, listOf("2", "a"), old = listOf("1", null), oldKind = 'K'),
            // REPLICA IDENTITY FULL: the whole old row
            Frames.update(8, listOf("5", "new"), old = listOf("5", "old"), oldKind = 'O'),
            Frames.delete(7, listOf("2", null)),
            Frames.commit(0x100, 0x130, 0),
        ).single()
        val (keyChange, full, delete) = tx.changes
        keyChange.oldValues shouldBe mapOf("id" to 1L, "label" to null)
        keyChange.newValues shouldBe mapOf("id" to 2L, "label" to "a")
        full.relation.replicaIdentity shouldBe 'f'
        full.relation.identityColumns shouldBe listOf("id", "label")
        full.oldValues shouldBe mapOf("id" to 5L, "label" to "old")
        delete.op shouldBe ChangeOp.DELETE
        delete.newValues shouldBe null
        delete.oldValues!!["id"] shouldBe 2L
    }

    @Test
    fun `a tuple that does not fit its relation is refused`() {
        val asm = TransactionAssembler()
        feed(asm, Frames.begin(0x100, 0, 1), Frames.relation(7, "app", "widgets", three, setOf("id")))
        shouldThrow<IllegalArgumentException> { feed(asm, Frames.insert(7, listOf("1", "a"))) }
            .message shouldContain "tuple has 2 cells, relation has 3 columns"
    }
}
