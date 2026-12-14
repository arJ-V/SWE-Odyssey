package com.fernbrook.cdc.core

import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test
import java.math.BigDecimal
import java.time.OffsetDateTime

class CodecsTest {
    private fun typmod(p: Int, s: Int) = ((p shl 16) or s) + 4

    @Test
    fun `numeric keeps the column's scale`() {
        Codecs.decode(PgTypes.NUMERIC, typmod(14, 2), "1049.50") shouldBe BigDecimal("1049.50")
        Codecs.decode(PgTypes.NUMERIC, typmod(14, 2), "12.00") shouldBe BigDecimal("12.00")
    }

    @Test
    fun `timestamptz with offset`() {
        Codecs.decode(PgTypes.TIMESTAMPTZ, -1, "2025-04-09 14:07:33.25+00") shouldBe OffsetDateTime.parse("2025-04-09T14:07:33.25Z")
    }

    @Test
    fun `text arrays`() {
        ArrayCodec.decode("{a,\"b c\",NULL}") shouldBe listOf("a", "b c", null)
    }
}
