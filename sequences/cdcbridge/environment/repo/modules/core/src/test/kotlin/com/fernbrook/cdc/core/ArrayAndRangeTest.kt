package com.fernbrook.cdc.core

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.types.shouldBeInstanceOf
import org.junit.jupiter.api.Test
import java.math.BigDecimal
import java.time.LocalDate
import java.time.OffsetDateTime

class ArrayAndRangeTest {
    @Test
    fun `one-dimensional arrays with quoting and NULLs`() {
        val a = ArrayText.parse("{a,\"b c\",NULL,\"NULL\",\"q\\\"x\",\"\"}")
        a.dimensions shouldBe listOf(6)
        a.elements shouldBe listOf("a", "b c", null, "NULL", "q\"x", "")
    }

    @Test
    fun `agrees with the codec table's array codec where both apply`() {
        val text = "{x,\"y z\",NULL}"
        ArrayText.parse(text).elements shouldBe ArrayCodec.decode(text)
    }

    @Test
    fun `multi-dimensional arrays and their nesting`() {
        val a = ArrayText.parse("{{1,2,3},{4,5,6}}")
        a.dimensions shouldBe listOf(2, 3)
        a.nested() shouldBe listOf(listOf("1", "2", "3"), listOf("4", "5", "6"))
        shouldThrow<ArrayText.ArrayFormatException> { ArrayText.parse("{{1,2},{3}}") }
            .message!! shouldContain "differ in length"
        shouldThrow<ArrayText.ArrayFormatException> { ArrayText.parse("{1,{2}}") }
    }

    @Test
    fun `dimension decorations and lower bounds`() {
        val a = ArrayText.parse("[0:2]={7,8,9}")
        a.lowerBounds shouldBe listOf(0)
        ArrayText.format(a) shouldBe "[0:2]={7,8,9}"
        shouldThrow<ArrayText.ArrayFormatException> { ArrayText.parse("[1:2]={7,8,9}") }
    }

    @Test
    fun `whitespace around unquoted elements is not part of them`() {
        ArrayText.parse("{ a , b }").elements shouldBe listOf("a", "b")
        ArrayText.parse(" {} ").isEmpty shouldBe true
    }

    @Test
    fun `format quotes what would read back differently, and round-trips`() {
        val values = listOf("plain", "with space", null, "null", "", "{brace}", "back\\slash", "a,b")
        val text = ArrayText.format(PgArray.of(values))
        text shouldBe "{plain,\"with space\",NULL,\"null\",\"\",\"{brace}\",\"back\\\\slash\",\"a,b\"}"
        ArrayText.parse(text).elements shouldBe values
    }

    @Test
    fun `box arrays use semicolons`() {
        val boxes = ArrayText.parse("{(1,1),(0,0);(2,2),(1,1)}", delimiter = ';')
        boxes.elements shouldBe listOf("(1,1),(0,0)", "(2,2),(1,1)")
        TypedArrayCodec.decode(1020, -1, "{(1,1),(0,0);(2,2),(1,1)}").elements.size shouldBe 2
    }

    @Test
    fun `typed arrays decode their elements through the codec table`() {
        val numerics = TypedArrayCodec.decode(1231, Frames.numeric(12, 2), "{1.50,2.25,NULL}")
        numerics.elements shouldBe listOf(
            Codecs.decode(PgTypes.NUMERIC, Frames.numeric(12, 2), "1.50"),
            Codecs.decode(PgTypes.NUMERIC, Frames.numeric(12, 2), "2.25"),
            null,
        )
        numerics.elements[0] shouldBe BigDecimal("1.50")
        val dates = TypedArrayCodec.decode(1182, -1, "{2026-01-31,2026-02-01}")
        dates.elements shouldBe listOf(LocalDate.of(2026, 1, 31), LocalDate.of(2026, 2, 1))
        val nested = TypedArrayCodec.decode(PgTypes.INT4_ARRAY, -1, "{{1,2},{3,4}}")
        nested.nested() shouldBe listOf(listOf(1, 2), listOf(3, 4))
        shouldThrow<IllegalArgumentException> { TypedArrayCodec.decode(PgTypes.TEXT, -1, "{a}") }
    }

    @Test
    fun `range texts`() {
        val r = RangeCodec.parseText("[1,10)")
        r.lower shouldBe RangeBound.Inclusive("1")
        r.upper shouldBe RangeBound.Exclusive("10")
        RangeCodec.parseText("(,5]").lower shouldBe RangeBound.Unbounded
        RangeCodec.parseText("[5,)").upper shouldBe RangeBound.Unbounded
        RangeCodec.parseText("empty").isEmpty shouldBe true
        RangeCodec.parseText("EMPTY").isEmpty shouldBe true
        RangeCodec.parseText("[\"a,b\",\"c\"\"d\")").lower shouldBe RangeBound.Inclusive("a,b")
        RangeCodec.parseText("[\"a,b\",\"c\"\"d\")").upper shouldBe RangeBound.Exclusive("c\"d")
        shouldThrow<RangeCodec.RangeFormatException> { RangeCodec.parseText("[1;2)") }
        shouldThrow<RangeCodec.RangeFormatException> { RangeCodec.parseText("1,2") }
    }

    @Test
    fun `ranges decode their bounds by the subtype`() {
        val dates = RangeCodec.decode(3912, "[2025-03-01,2025-04-01)")
        dates.lower shouldBe RangeBound.Inclusive(LocalDate.of(2025, 3, 1))
        val times = RangeCodec.decode(3910, "[\"2025-03-01 00:00:00+00\",\"2025-03-02 00:00:00+00\")")
        times.lower.valueOrNull.shouldBeInstanceOf<OffsetDateTime>()
        val numbers = RangeCodec.decode(3906, "[1.5,2.25]")
        numbers.lower.valueOrNull.toString() shouldBe Codecs.decode(PgTypes.NUMERIC, -1, "1.5").toString()
        RangeCodec.decode(3904, "empty") shouldBe PgRange.EMPTY
        RangeCodec.format(RangeCodec.decode(3904, "[1,10)")) shouldBe "[1,10)"
        RangeCodec.format(RangeCodec.decode(3904, "(,10)")) shouldBe "(,10)"
    }

    @Test
    fun `multiranges`() {
        RangeCodec.splitMulti("{[1,3),[7,9)}") shouldBe listOf("[1,3)", "[7,9)")
        RangeCodec.splitMulti("{}") shouldBe emptyList()
        val m = RangeCodec.decodeMulti(4451, "{[1,3), [7,9)}")
        m.map { it.lower } shouldBe listOf(RangeBound.Inclusive(1), RangeBound.Inclusive(7))
    }

    @Test
    fun `the type-aware decoder routes by type`() {
        TypeAwareDecoder.route(PgTypes.NUMERIC) shouldBe TypeAwareDecoder.Route.CODEC_TABLE
        TypeAwareDecoder.route(1231) shouldBe TypeAwareDecoder.Route.ARRAY
        TypeAwareDecoder.route(3906) shouldBe TypeAwareDecoder.Route.RANGE
        TypeAwareDecoder.route(4532) shouldBe TypeAwareDecoder.Route.MULTIRANGE
        TypeAwareDecoder.route(PgTypes.INTERVAL) shouldBe TypeAwareDecoder.Route.INTERVAL
        TypeAwareDecoder.route(790) shouldBe TypeAwareDecoder.Route.MONEY
        TypeAwareDecoder.route(869) shouldBe TypeAwareDecoder.Route.NETWORK
        TypeAwareDecoder.route(3614) shouldBe TypeAwareDecoder.Route.TEXT
        TypeAwareDecoder.decode(PgTypes.INT4, -1, null) shouldBe null
        shouldThrow<IllegalArgumentException> { TypeAwareDecoder.decode(869, -1, "300.1.1.1") }
            .message!! shouldContain "inet"
    }

    @Test
    fun `values render as Postgres text`() {
        ValueText.render(BigDecimal("12.50")) shouldBe "12.50"
        ValueText.render(byteArrayOf(0x0a, 0x7f)) shouldBe "\\x0a7f"
        ValueText.render(PgArray.of(listOf(1, null, 3))) shouldBe "{1,NULL,3}"
        ValueText.render("a long value", maxWidth = 8) shouldBe "a lon..."
        ValueText.quoted("it's") shouldBe "'it''s'"
        ValueText.quoted(null) shouldBe "null"
    }
}
