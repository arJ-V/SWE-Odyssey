package com.fernbrook.cdc.core

import java.math.BigDecimal
import java.math.RoundingMode
import java.time.Duration

/**
 * An interval as Postgres stores it: months, days and microseconds, kept apart because a month is
 * not a fixed number of days nor a day a fixed number of hours (across a DST change). Postgres
 * compares intervals as if a month were 30 days and a day 24 hours; [compareTo] does the same, so
 * `1 mon` equals `30 days` here as it does in SQL.
 */
data class PgInterval(val months: Int, val days: Int, val micros: Long) : Comparable<PgInterval> {
    /** Microseconds with 30-day months and 24-hour days, the linearization Postgres compares by. */
    val linearMicros: BigDecimal
        get() = BigDecimal.valueOf(months.toLong() * 30 + days).multiply(BigDecimal.valueOf(MICROS_PER_DAY)).add(BigDecimal.valueOf(micros))

    override fun compareTo(other: PgInterval): Int = linearMicros.compareTo(other.linearMicros)

    /** A [Duration] under the same linearization; exact for intervals without months or days. */
    fun toDuration(): Duration = Duration.ofSeconds(0, 0).plusDays(months.toLong() * 30 + days).plusNanos(Math.multiplyExact(micros, 1000L))

    override fun toString(): String = IntervalCodec.formatPostgres(this)

    companion object {
        const val MICROS_PER_SECOND = 1_000_000L
        const val MICROS_PER_MINUTE = 60 * MICROS_PER_SECOND
        const val MICROS_PER_HOUR = 60 * MICROS_PER_MINUTE
        const val MICROS_PER_DAY = 24 * MICROS_PER_HOUR
        val ZERO = PgInterval(0, 0, 0)
    }
}

/**
 * Intervals in the output styles of the server's `IntervalStyle` setting. A walsender
 * prints values with its own session's style; nothing makes it the default `postgres`, so the three
 * styles that print fields with units are read (`sql_standard` is refused with a clear error):
 *
 * | style | example |
 * |---|---|
 * | `postgres` | `1 year 2 mons 3 days 04:05:06.5`, `-1 days +02:03:00` |
 * | `postgres_verbose` | `@ 1 year 2 mons 3 days 4 hours 5 mins 6.5 secs ago` |
 * | `iso_8601` | `P1Y2M3DT4H5M6.5S` |
 */
object IntervalCodec {
    class IntervalFormatException(message: String) : IllegalArgumentException(message)

    fun decode(text: String): PgInterval {
        val t = text.trim()
        if (t.isEmpty()) fail(text, "empty")
        if (t == "0") return PgInterval.ZERO
        return when {
            t.startsWith("P") || t.startsWith("-P") -> iso(t, text)
            t.startsWith("@") -> verbose(t.removePrefix("@").trim(), text)
            SQL_STANDARD.containsMatchIn(t) -> fail(text, "sql_standard interval style; set IntervalStyle to postgres or iso_8601")
            else -> postgres(t, text)
        }
    }

    /** `postgres` style, as `interval_out` prints it by default. */
    fun formatPostgres(i: PgInterval): String {
        val sb = StringBuilder()
        var isZero = true
        var isBefore = false
        fun part(value: Int, unit: String) {
            if (value == 0) return
            if (!isZero) sb.append(' ')
            if (isBefore && value > 0) sb.append('+')
            sb.append(value).append(' ').append(unit)
            if (value != 1) sb.append('s')
            isBefore = value < 0
            isZero = false
        }
        part(i.months / 12, "year")
        part(i.months % 12, "mon")
        part(i.days, "day")
        if (isZero || i.micros != 0L) {
            val minus = i.micros < 0
            val abs = Math.abs(i.micros)
            if (!isZero) sb.append(' ')
            sb.append(if (minus) "-" else if (isBefore) "+" else "")
            sb.append("%02d:%02d:%02d".format(abs / PgInterval.MICROS_PER_HOUR, abs / PgInterval.MICROS_PER_MINUTE % 60, abs / PgInterval.MICROS_PER_SECOND % 60))
            appendFraction(sb, abs % PgInterval.MICROS_PER_SECOND)
        }
        return sb.toString()
    }

    private fun appendFraction(sb: StringBuilder, micros: Long) {
        if (micros == 0L) return
        sb.append('.').append("%06d".format(micros).trimEnd('0'))
    }

    // -- postgres and postgres_verbose ---------------------------------------------------------

    private val TIME = Regex("([+-])?(\\d+):(\\d{1,2})(?::(\\d{1,2})(?:\\.(\\d{1,6})\\d*)?)?")

    private val UNITS: Map<String, Part> = buildMap {
        fun alias(unit: Part, vararg names: String) { for (n in names) this[n] = unit }
        alias(Part.MILLENNIUM, "millennium", "millennia", "mil", "mils")
        alias(Part.CENTURY, "century", "centuries", "c", "cent")
        alias(Part.DECADE, "decade", "decades", "dec", "decs")
        alias(Part.YEAR, "year", "years", "y", "yr", "yrs")
        alias(Part.MONTH, "mon", "mons", "month", "months")
        alias(Part.WEEK, "week", "weeks", "w")
        alias(Part.DAY, "day", "days", "d")
        alias(Part.HOUR, "hour", "hours", "h", "hr", "hrs")
        alias(Part.MINUTE, "min", "mins", "minute", "minutes", "m")
        alias(Part.SECOND, "sec", "secs", "second", "seconds", "s")
        alias(Part.MILLISECOND, "millisecond", "milliseconds", "ms", "msec", "msecs")
        alias(Part.MICROSECOND, "microsecond", "microseconds", "us", "usec", "usecs")
    }

    private enum class Part { MILLENNIUM, CENTURY, DECADE, YEAR, MONTH, WEEK, DAY, HOUR, MINUTE, SECOND, MILLISECOND, MICROSECOND }

    private class Acc {
        var months = 0L
        var days = 0L
        var micros = 0L

        fun add(unit: Part, value: BigDecimal, text: String) {
            fun whole(): Long = try { value.longValueExact() } catch (e: ArithmeticException) {
                fail(text, "a fractional ${unit.name.lowercase()} is not supported")
            }
            fun us(per: Long): Long = value.multiply(BigDecimal.valueOf(per)).setScale(0, RoundingMode.HALF_EVEN).longValueExact()
            when (unit) {
                Part.MILLENNIUM -> months += whole() * 12_000
                Part.CENTURY -> months += whole() * 1_200
                Part.DECADE -> months += whole() * 120
                Part.YEAR -> months += whole() * 12
                Part.MONTH -> months += whole()
                Part.WEEK -> days += whole() * 7
                Part.DAY -> days += whole()
                Part.HOUR -> micros += us(PgInterval.MICROS_PER_HOUR)
                Part.MINUTE -> micros += us(PgInterval.MICROS_PER_MINUTE)
                Part.SECOND -> micros += us(PgInterval.MICROS_PER_SECOND)
                Part.MILLISECOND -> micros += us(1_000)
                Part.MICROSECOND -> micros += us(1)
            }
        }

        fun time(m: MatchResult) {
            val negative = m.groupValues[1] == "-"
            val h = m.groupValues[2].toLong()
            val mi = m.groupValues[3].toLong()
            val s = m.groupValues[4].ifEmpty { "0" }.toLong()
            val frac = m.groupValues[5].padEnd(6, '0').ifEmpty { "0" }.toLong()
            val us = h * PgInterval.MICROS_PER_HOUR + mi * PgInterval.MICROS_PER_MINUTE + s * PgInterval.MICROS_PER_SECOND + frac
            micros += if (negative) -us else us
        }

        fun result(text: String, negate: Boolean): PgInterval {
            val sign = if (negate) -1 else 1
            if (months !in Int.MIN_VALUE..Int.MAX_VALUE || days !in Int.MIN_VALUE..Int.MAX_VALUE) fail(text, "out of range")
            return PgInterval((months * sign).toInt(), (days * sign).toInt(), micros * sign)
        }
    }

    private fun postgres(t: String, text: String): PgInterval = units(t.split(Regex("\\s+")), text, negateAll = false)

    private fun verbose(t: String, text: String): PgInterval {
        val tokens = t.split(Regex("\\s+")).toMutableList()
        val ago = tokens.lastOrNull().equals("ago", ignoreCase = true)
        if (ago) tokens.removeAt(tokens.lastIndex)
        return units(tokens, text, negateAll = ago)
    }

    private fun units(tokens: List<String>, text: String, negateAll: Boolean): PgInterval {
        val acc = Acc()
        var i = 0
        while (i < tokens.size) {
            val tok = tokens[i]
            val time = TIME.matchEntire(tok)
            if (time != null) { acc.time(time); i++; continue }
            val number = tok.toBigDecimalOrNull() ?: fail(text, "unexpected '$tok'")
            val unitName = tokens.getOrNull(i + 1)?.lowercase() ?: fail(text, "number '$tok' without a unit")
            val unit = UNITS[unitName] ?: fail(text, "unknown unit '$unitName'")
            acc.add(unit, number, text)
            i += 2
        }
        return acc.result(text, negateAll)
    }

    /** `1-2` (years-months) or `3 4:05:06` (days and a time without units): only sql_standard prints these. */
    private val SQL_STANDARD = Regex("(^|\\s)[+-]?\\d+-\\d+(\\s|$)|^[+-]?\\d+ [+-]?\\d+:\\d{2}:\\d{2}")

    // -- iso_8601 --------------------------------------------------------------------------------

    private val ISO = Regex("(-)?P(?:([+-]?\\d+)Y)?(?:([+-]?\\d+)M)?(?:([+-]?\\d+)W)?(?:([+-]?\\d+)D)?" +
        "(?:T(?:([+-]?\\d+)H)?(?:([+-]?\\d+)M)?(?:([+-]?\\d+(?:\\.\\d+)?)S)?)?")

    private fun iso(t: String, text: String): PgInterval {
        val m = ISO.matchEntire(t) ?: fail(text, "not an ISO 8601 duration")
        val g = m.groupValues
        val acc = Acc()
        fun n(i: Int) = g[i].takeIf { it.isNotEmpty() }?.let { BigDecimal(it) }
        n(2)?.let { acc.add(Part.YEAR, it, text) }
        n(3)?.let { acc.add(Part.MONTH, it, text) }
        n(4)?.let { acc.add(Part.WEEK, it, text) }
        n(5)?.let { acc.add(Part.DAY, it, text) }
        n(6)?.let { acc.add(Part.HOUR, it, text) }
        n(7)?.let { acc.add(Part.MINUTE, it, text) }
        n(8)?.let { acc.add(Part.SECOND, it, text) }
        return acc.result(text, negate = g[1] == "-")
    }

    private fun fail(text: String, message: String): Nothing =
        throw IntervalFormatException("invalid interval '${text.take(60)}': $message")
}
