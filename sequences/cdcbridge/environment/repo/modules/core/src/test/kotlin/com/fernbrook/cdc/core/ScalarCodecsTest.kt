package com.fernbrook.cdc.core

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test
import java.math.BigDecimal
import java.time.Duration

class ScalarCodecsTest {
    private val h = PgInterval.MICROS_PER_HOUR
    private val m = PgInterval.MICROS_PER_MINUTE
    private val s = PgInterval.MICROS_PER_SECOND

    @Test
    fun `intervals in postgres style`() {
        IntervalCodec.decode("1 year 2 mons 3 days 04:05:06.5") shouldBe PgInterval(14, 3, 4 * h + 5 * m + 6 * s + 500_000)
        IntervalCodec.decode("-1 days +02:03:00") shouldBe PgInterval(0, -1, 2 * h + 3 * m)
        IntervalCodec.decode("00:00:00") shouldBe PgInterval.ZERO
        IntervalCodec.decode("-00:00:01") shouldBe PgInterval(0, 0, -s)
        IntervalCodec.decode("100:00:00") shouldBe PgInterval(0, 0, 100 * h)
        IntervalCodec.decode("3 mons") shouldBe PgInterval(3, 0, 0)
        IntervalCodec.decode("1 day") shouldBe PgInterval(0, 1, 0)
    }

    @Test
    fun `postgres style output, as interval_out prints it`() {
        val cases = listOf(
            "1 year 2 mons 3 days 04:05:06.5", "-1 days +02:03:00", "00:00:00", "-00:00:01", "1 mon", "2 years",
            "1 year 10 mons", "3 days", "-3 days -04:00:00", "01:02:03.000004", "1 day 00:00:01",
        )
        for (c in cases) IntervalCodec.formatPostgres(IntervalCodec.decode(c)) shouldBe c
    }

    @Test
    fun `verbose and iso styles`() {
        IntervalCodec.decode("@ 1 year 2 mons 3 days 4 hours 5 mins 6.5 secs") shouldBe PgInterval(14, 3, 4 * h + 5 * m + 6 * s + 500_000)
        IntervalCodec.decode("@ 2 days 1 hour ago") shouldBe PgInterval(0, -2, -h)
        IntervalCodec.decode("0") shouldBe PgInterval.ZERO
        IntervalCodec.decode("P1Y2M3DT4H5M6.5S") shouldBe PgInterval(14, 3, 4 * h + 5 * m + 6 * s + 500_000)
        IntervalCodec.decode("P-1DT2H") shouldBe PgInterval(0, -1, 2 * h)
        IntervalCodec.decode("PT0S") shouldBe PgInterval.ZERO
        IntervalCodec.decode("P2W") shouldBe PgInterval(0, 14, 0)
    }

    @Test
    fun `intervals compare as Postgres compares them`() {
        (IntervalCodec.decode("1 mon") == IntervalCodec.decode("30 days")) shouldBe false
        IntervalCodec.decode("1 mon").compareTo(IntervalCodec.decode("30 days")) shouldBe 0
        (IntervalCodec.decode("1 day") > IntervalCodec.decode("23:59:59")) shouldBe true
        IntervalCodec.decode("01:30:00").toDuration() shouldBe Duration.ofMinutes(90)
        PgInterval(0, 0, 90 * m).toString() shouldBe "01:30:00"
    }

    @Test
    fun `intervals refuse what they cannot represent`() {
        shouldThrow<IntervalCodec.IntervalFormatException> { IntervalCodec.decode("1.5 days") }.message!! shouldContain "fractional"
        shouldThrow<IntervalCodec.IntervalFormatException> { IntervalCodec.decode("3 fortnights") }.message!! shouldContain "unknown unit"
        shouldThrow<IntervalCodec.IntervalFormatException> { IntervalCodec.decode("") }
        shouldThrow<IntervalCodec.IntervalFormatException> { IntervalCodec.decode("PXY") }
        shouldThrow<IntervalCodec.IntervalFormatException> { IntervalCodec.decode("+1-2 -3 +4:05:06") }.message!! shouldContain "sql_standard"
        shouldThrow<IntervalCodec.IntervalFormatException> { IntervalCodec.decode("3 4:05:06") }.message!! shouldContain "sql_standard"
    }

    @Test
    fun `money is decoded by the codec table's numeric entry`() {
        val c = MoneyCodec()
        c.canonical("$1,234.50") shouldBe "1234.50"
        c.canonical("-$1,234.50") shouldBe "-1234.50"
        c.canonical("($12.75)") shouldBe "-12.75"
        c.canonical("£0.25") shouldBe "0.25"
        c.decode("$1,234.50") shouldBe Codecs.decode(PgTypes.NUMERIC, TypeModifiers.numericTypmod(6, 2), "1234.50")
        c.decode("$1,234.50") shouldBe BigDecimal("1234.50")
        c.decode("-$0.75") shouldBe BigDecimal("-0.75")
        MoneyCodec(MoneyFormat.CONTINENTAL).canonical("1.234,50 €") shouldBe "1234.50"
        shouldThrow<MoneyCodec.MoneyFormatException> { c.canonical("$1.2.3") }
        shouldThrow<MoneyCodec.MoneyFormatException> { c.canonical("$1.234") }.message!! shouldContain "fraction digit"
        shouldThrow<MoneyCodec.MoneyFormatException> { c.canonical("$") }
    }

    @Test
    fun `inet and cidr`() {
        NetworkCodecs.inet("192.168.0.10").toString() shouldBe "192.168.0.10"
        NetworkCodecs.inet("192.168.0.10/24").toString() shouldBe "192.168.0.10/24"
        NetworkCodecs.cidr("10.1.0.0/16").toString() shouldBe "10.1.0.0/16"
        NetworkCodecs.cidr("10.1").toString() shouldBe "10.1.0.0/16"
        shouldThrow<NetworkCodecs.NetworkFormatException> { NetworkCodecs.cidr("10.1.2.3/16") }.message!! shouldContain "right of the mask"
        shouldThrow<NetworkCodecs.NetworkFormatException> { NetworkCodecs.inet("10.1.2") }
        shouldThrow<NetworkCodecs.NetworkFormatException> { NetworkCodecs.inet("example.com") }
        shouldThrow<NetworkCodecs.NetworkFormatException> { NetworkCodecs.inet("10.0.0.1/33") }
    }

    @Test
    fun `IPv6 is printed in its canonical form`() {
        NetworkCodecs.inet("2001:0db8:0000:0000:0000:0000:0000:0001").toString() shouldBe "2001:db8::1"
        NetworkCodecs.inet("2001:db8:0:0:1:0:0:1").toString() shouldBe "2001:db8::1:0:0:1"
        NetworkCodecs.inet("::").toString() shouldBe "::"
        NetworkCodecs.inet("::1").toString() shouldBe "::1"
        NetworkCodecs.inet("fe80::/10").toString() shouldBe "fe80::/10"
        NetworkCodecs.inet("::ffff:192.0.2.1").toString() shouldBe "::ffff:192.0.2.1"
        NetworkCodecs.inet("2001:db8:1:2:3:4:5:6").toString() shouldBe "2001:db8:1:2:3:4:5:6"
        shouldThrow<NetworkCodecs.NetworkFormatException> { NetworkCodecs.inet("1::2::3") }
    }

    @Test
    fun `mac addresses`() {
        NetworkCodecs.macaddr("08:00:2B:01:02:03").toString() shouldBe "08:00:2b:01:02:03"
        NetworkCodecs.macaddr("08-00-2b-01-02-03") shouldBe NetworkCodecs.macaddr("08:00:2b:01:02:03")
        NetworkCodecs.macaddr8("08:00:2b:01:02:03:04:05").toString() shouldBe "08:00:2b:01:02:03:04:05"
        shouldThrow<NetworkCodecs.NetworkFormatException> { NetworkCodecs.macaddr("08:00:2b") }
    }
}
