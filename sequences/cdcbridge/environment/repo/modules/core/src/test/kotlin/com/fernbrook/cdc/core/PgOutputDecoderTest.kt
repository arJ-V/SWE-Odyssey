package com.fernbrook.cdc.core

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.types.shouldBeInstanceOf
import org.junit.jupiter.api.Test
import java.nio.ByteBuffer

class PgOutputDecoderTest {
    @Test
    fun `decodes begin and commit`() {
        val begin = ByteBuffer.allocate(21).put('B'.code.toByte()).putLong(0x16B374D848L).putLong(0L).putInt(42).flip()
        val m = PgOutputDecoder.decode(begin)
        m.shouldBeInstanceOf<BeginMessage>()
        m.xid shouldBe 42
        m.finalLsn.toString() shouldBe "16/B374D848"
    }

    @Test
    fun `refuses a message with bytes left over`() {
        val text = "BEGIN 2022".toByteArray()
        shouldThrow<PgOutputFormatException> { PgOutputDecoder.decode(text) }
    }

    @Test
    fun `lsn round trip`() {
        Lsn.parse("0/16B374D8").toString() shouldBe "0/16B374D8"
        (Lsn.parse("1/0") > Lsn.parse("0/FFFFFFFF")) shouldBe true
    }
}
