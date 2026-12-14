package com.fernbrook.cdc.core

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldStartWith
import org.junit.jupiter.api.Test
import java.math.BigDecimal

class ProtocolTest {
    private val invoices = Frames.relation(
        16400, "app", "invoices",
        listOf(Triple("id", PgTypes.INT8, -1), Triple("total_amount", PgTypes.NUMERIC, Frames.numeric(14, 2)), Triple("notes", PgTypes.TEXT, -1)),
        keys = setOf("id"),
    )

    @Test
    fun `fixed lengths of the protocol 1 messages`() {
        PgOutputLayout.messages.getValue('B').fixedLength shouldBe 21
        PgOutputLayout.messages.getValue('C').fixedLength shouldBe 26
        Frames.begin(1, 2, 3).size shouldBe 21
        Frames.commit(1, 2, 3).size shouldBe 26
    }

    @Test
    fun `measure agrees with the decoder on every message kind`() {
        val all = listOf(
            Frames.begin(0x16B374D8L, 0, 7), invoices, Frames.insert(16400, listOf("1", "12.50", null)),
            Frames.update(16400, listOf("1", "13.00", "x"), old = listOf("1", null, null)), Frames.delete(16400, listOf("1", null, null)),
            Frames.truncate(1, 16400, 16401), Frames.origin(99, "upstream"), Frames.type(70001, "app", "mood"),
            Frames.commit(0x16B374D8L, 0x16B37500L, 0),
        )
        for (bytes in all) {
            PgOutputDecoder.decode(bytes)
            PgOutputLayout.measure(bytes) shouldBe bytes.size
            PgOutputLayout.describe(bytes).problem shouldBe null
        }
        PgOutputLayout.measure(Frames.begin(1, 2, 3) + byteArrayOf(9, 9)) shouldBe 21
    }

    @Test
    fun `describe shows fields with their offsets`() {
        val frame = PgOutputLayout.describe(Frames.begin(0x16B374D8L, 0, 42))
        frame.name shouldBe "Begin"
        frame.fields.map { it.name } shouldContainExactly listOf("final_lsn", "commit_ts", "xid")
        frame.fields[0].value shouldBe "0/16B374D8"
        frame.fields[2].offset shouldBe 17
        frame.render() shouldContain "xid"
        PgOutputLayout.describe(invoices).fields.last().value shouldBe "3 column(s): id, total_amount, notes"
        PgOutputLayout.describe(Frames.truncate(0, 5, 6)).fields.last().value shouldBe "5, 6"
    }

    @Test
    fun `explain says where a message stops fitting`() {
        val short = Frames.commit(1, 2, 3).copyOf(15)
        PgOutputLayout.explain(short) shouldContain "field end_lsn"
        PgOutputLayout.explain(Frames.begin(1, 2, 3) + byteArrayOf(0)) shouldContain "1 byte(s) left over"
        PgOutputLayout.explain("BEGIN 2022".toByteArray()) shouldContain "the payload is text"
        PgOutputLayout.explain("table app.x: INSERT".toByteArray()) shouldContain "not a pgoutput message"
        PgOutputLayout.explain(byteArrayOf('S'.code.toByte(), 0, 0, 0, 1)) shouldContain "protocol 2"
        PgOutputLayout.describe(ByteArray(0)).problem shouldBe "no bytes"
        PgOutputLayout.measure(short) shouldBe null
    }

    @Test
    fun `a trace shows transactions, relations and values as the bridge decodes them`() {
        val trace = MessageTrace()
        val lines = listOf(
            trace.accept(Lsn(0x100), Frames.begin(0x200, 0, 7)),
            trace.accept(Lsn(0x100), invoices),
            trace.accept(Lsn(0x110), Frames.insert(16400, listOf("1", "12.50", "it's"))),
            trace.accept(Lsn(0x120), Frames.update(16400, listOf("2", "13.00", null), old = listOf("1", null, null))),
            trace.accept(Lsn(0x200), Frames.commit(0x200, 0x230, 0)),
        )
        lines[0] shouldStartWith "0/100  BEGIN xid 7"
        lines[1] shouldBe "0/100  RELATION app.invoices (id 16400): *id bigint, total_amount numeric(14,2), notes text"
        val decoded = TupleDecoder.decode(PgOutputDecoder.decode(invoices) as RelationMessage, TupleData(listOf(Cell.Text("1"), Cell.Text("12.50"), Cell.Null)))
        lines[2] shouldBe "0/110  INSERT app.invoices {id=1, total_amount=${ValueText.render(decoded["total_amount"])}, notes='it''s'}"
        lines[3] shouldContain " old key {id=1"
        lines[4] shouldBe "0/200  COMMIT 0/200, end 0/230"
        trace.summary() shouldBe "1 transaction(s), 2 change(s)"
    }

    @Test
    fun `a trace decodes values the codec table keeps as text`() {
        val trace = MessageTrace()
        trace.accept(Lsn(1), Frames.begin(2, 0, 1))
        trace.accept(Lsn(1), Frames.relation(16500, "app", "slots", listOf(Triple("id", PgTypes.INT4, -1), Triple("window", 3910, -1), Triple("lead", PgTypes.INTERVAL, -1)), setOf("id")))
        val line = trace.accept(Lsn(1), Frames.insert(16500, listOf("1", "[\"2025-03-01 00:00:00+00\",)", "P1D")))
        line shouldContain "window=[2025-03-01T00:00Z,)"
        line shouldContain "lead=1 day"
    }

    @Test
    fun `a trace keeps going past a message that is not pgoutput`() {
        val trace = MessageTrace()
        trace.accept(Lsn(5), "BEGIN 731".toByteArray()) shouldContain "?  'B' Begin"
        trace.accept(Lsn(6), Frames.begin(9, 0, 1)) shouldContain "BEGIN xid 1"
        trace.accept(Lsn(6), Frames.insert(777, listOf("1"))) shouldContain "no Relation message seen"
        trace.summary() shouldContain "1 message(s) not pgoutput protocol 1"
    }

    @Test
    fun `origins are tracked per transaction`() {
        val trace = MessageTrace()
        trace.accept(Lsn(1), Frames.begin(2, 0, 1))
        trace.accept(Lsn(1), Frames.origin(0x99, "eu_node"))
        trace.accept(Lsn(1), invoices)
        trace.accept(Lsn(1), Frames.insert(16400, listOf("5", "1.00", null))) shouldContain "[origin eu_node]"
        trace.accept(Lsn(2), Frames.commit(2, 3, 0))
        trace.accept(Lsn(3), Frames.begin(4, 0, 2))
        trace.accept(Lsn(3), Frames.insert(16400, listOf("6", "1.00", null))).contains("origin") shouldBe false
        trace.accept(Lsn(4), Frames.commit(4, 5, 0))
        trace.summary() shouldBe "2 transaction(s), 2 change(s); from origins: eu_node 1"

        val tracker = OriginTracker()
        tracker.accept(PgOutputDecoder.decode(Frames.begin(1, 0, 1)))
        tracker.accept(PgOutputDecoder.decode(Frames.origin(7, "a")))
        shouldThrow<IllegalStateException> { tracker.accept(PgOutputDecoder.decode(Frames.origin(7, "b"))) }
        tracker.accept(PgOutputDecoder.decode(Frames.commit(1, 2, 0)))
        tracker.byOrigin() shouldBe mapOf("a" to 1)
        tracker.localTransactions shouldBe 0
    }

    @Test
    fun `truncates name their relations and options`() {
        val trace = MessageTrace()
        trace.accept(Lsn(1), invoices)
        trace.accept(Lsn(2), Frames.truncate(3, 16400)) shouldBe "0/2  TRUNCATE app.invoices (cascade, restart identity)"
    }

    @Test
    fun `the registry learns the shop's types from Type messages and the catalog`() {
        val types = TypeRegistry()
        types.accept(PgOutputDecoder.decode(Frames.type(70001, "app", "mood")) as TypeMessage)
        types.get(70001)!!.kind shouldBe UserTypeKind.UNKNOWN
        types.loadCatalog(
            typeRows = listOf(
                mapOf("oid" to "70001", "nspname" to "app", "typname" to "mood", "typtype" to "e", "base_oid" to null, "array_oid" to "70000"),
                mapOf("oid" to "70002", "nspname" to "app", "typname" to "money_amount", "typtype" to "d", "base_oid" to "1700", "array_oid" to "0"),
                mapOf("oid" to "70003", "nspname" to "app", "typname" to "positive_amount", "typtype" to "d", "base_oid" to "70002", "array_oid" to "0"),
            ),
            enumRows = listOf(
                mapOf("oid" to "70001", "label" to "calm"), mapOf("oid" to "70001", "label" to "busy"),
            ),
        )
        types.get(70001)!!.labels shouldBe listOf("calm", "busy")
        types.enumValue(70001, "busy") shouldBe EnumValue("app.mood", "busy", 1)
        types.enumValue(70001, "frantic")!!.ordinal shouldBe null
        types.representation(70003) shouldBe PgTypes.NUMERIC
        types.displayName(70000) shouldBe "app.mood[]"
        types.displayName(PgTypes.VARCHAR, 24) shouldBe "character varying(20)"
        TypeAwareDecoder.route(70003, types) shouldBe TypeAwareDecoder.Route.CODEC_TABLE
        TypeAwareDecoder.decode(70003, Frames.numeric(10, 2), "2.50", types) shouldBe BigDecimal("2.50")
        TypeAwareDecoder.decode(70001, -1, "calm", types) shouldBe EnumValue("app.mood", "calm", 0)
        TypedArrayCodec.decode(70000, -1, "{calm,busy}", types).elements.map { (it as EnumValue).ordinal } shouldBe listOf(0, 1)
    }

    @Test
    fun `lsn arithmetic`() {
        val a = Lsn.parse("16/B374D848")
        (a + 0x10L).toString() shouldBe "16/B374D858"
        (a - 0x48L).toString() shouldBe "16/B374D800"
        Lsn.parse("1/0").bytesAfter(Lsn.parse("0/FFFFFFF0")) shouldBe 16L
        Lsn.parse("0/10").bytesAfter(Lsn.parse("0/20")) shouldBe -16L
        LsnMath.padded(Lsn.parse("0/16B374D8")) shouldBe "0/16B374D8"
        LsnMath.padded(Lsn.parse("0/1D8")) shouldBe "0/000001D8"
        shouldThrow<ArithmeticException> { Lsn.ZERO - 1L }
        LsnMath.min(Lsn(1), Lsn(2)) shouldBe Lsn(1)
        val r = LsnRange(Lsn.parse("0/100"), Lsn.parse("0/200"))
        r.bytes shouldBe 0x100L
        (Lsn.parse("0/1FF") in r) shouldBe true
        (Lsn.parse("0/200") in r) shouldBe false
        shouldThrow<IllegalArgumentException> { LsnRange(Lsn(2), Lsn(1)) }
    }

    @Test
    fun `segment files, for the default and a 64 MB geometry`() {
        val g16 = WalGeometry()
        g16.segmentFileName(Lsn.parse("16/B374D848")) shouldBe "0000000100000016000000B3"
        g16.segmentFileStart("0000000100000016000000B3") shouldBe Lsn.parse("16/B3000000")
        g16.offsetInSegment(Lsn.parse("16/B374D848")) shouldBe 0x74D848L
        g16.pageStart(Lsn.parse("16/B374D848")) shouldBe Lsn.parse("16/B374C000")
        val g64 = WalGeometry.fromSettings("64MB")
        g64.segmentFileName(Lsn.parse("0/A4C1D2E8")) shouldBe "000000010000000000000029"
        g64.segmentFileName(Lsn.parse("1/00300000")) shouldBe "000000010000000100000000"
        g64.segmentsSpanned(LsnRange(Lsn.parse("0/3FFFFFF"), Lsn.parse("0/8000001"))) shouldBe 3L
        g64.segmentsSpanned(LsnRange(Lsn.parse("0/8000000"), Lsn.parse("0/8000000"))) shouldBe 0L
        shouldThrow<IllegalArgumentException> { WalGeometry(segmentSize = 3L shl 20) }
        shouldThrow<IllegalArgumentException> { g64.segmentFileStart("000000010000000000000040") }
    }

    @Test
    fun `slot retention`() {
        val g = WalGeometry.fromSettings("64MB")
        val r = SlotRetention.of(Lsn.parse("0/A0000000"), Lsn.parse("0/A8000000"), Lsn.parse("0/AC000000"), g)!!
        r.retained.bytes shouldBe 0xC000000L
        r.behind!!.bytes shouldBe 0x4000000L
        r.segments shouldBe 3L
        r.describe() shouldBe "retains 192 MB (3 segment file(s)) from 0/A0000000, confirmed 64 MB behind"
        SlotRetention.of(null, null, Lsn(1), g) shouldBe null
    }

    @Test
    fun `sizes print as pg_size_pretty prints them`() {
        WalSizes.pretty(0) shouldBe "0 bytes"
        WalSizes.pretty(10239) shouldBe "10239 bytes"
        WalSizes.pretty(10240) shouldBe "10 kB"
        WalSizes.pretty(1L shl 20) shouldBe "1024 kB"
        WalSizes.pretty(9L shl 20) shouldBe "9216 kB"
        WalSizes.pretty(20L shl 20) shouldBe "20 MB"
        WalSizes.pretty(15L shl 30) shouldBe "15 GB"
        WalSizes.pretty(-10240) shouldBe "-10 kB"
        WalSizes.parse("16MB") shouldBe (16L shl 20)
        WalSizes.parse("8192") shouldBe 8192L
        WalSizes.parse("1GB") shouldBe (1L shl 30)
        shouldThrow<IllegalArgumentException> { WalSizes.parse("lots") }
    }
}
