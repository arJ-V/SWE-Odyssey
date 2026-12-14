package com.fernbrook.cdc.core

/**
 * `atttypmod`, the type modifier a Relation message sends with every column (and
 * `pg_attribute.atttypmod` holds), decoded per type. -1 means "no modifier". Each type packs its
 * modifier differently; the layouts below are the server's (`*typmodin` functions) and have been
 * stable since Postgres 8.4, with one exception noted at [numeric].
 */
object TypeModifiers {
    /** `VARHDRSZ`: character and numeric modifiers are offset by the size of a varlena header. */
    private const val VARHDRSZ = 4

    /** A numeric column's declared precision and scale. Scale may be negative (Postgres 15+). */
    data class NumericModifier(val precision: Int, val scale: Int) {
        override fun toString(): String = "($precision,$scale)"
    }

    /**
     * numeric(p,s): `((p << 16) | (s & 0x7ff)) + VARHDRSZ`. Since Postgres 15 the scale is an
     * 11-bit two's-complement field and may be negative (`numeric(5,-2)` rounds to hundreds);
     * [PgTypes.numericScale] reads the low 16 bits, which is the same for every scale from 0 up.
     */
    fun numeric(typmod: Int): NumericModifier? {
        if (typmod < VARHDRSZ) return null
        val packed = typmod - VARHDRSZ
        val precision = (packed shr 16) and 0xFFFF
        val scale = ((packed and 0x7FF) xor 1024) - 1024
        return NumericModifier(precision, scale)
    }

    /** The modifier numeric(p,s) is stored with; the inverse of [numeric]. */
    fun numericTypmod(precision: Int, scale: Int): Int {
        require(precision in 1..1000) { "numeric precision $precision must be between 1 and 1000" }
        require(scale in -1000..1000) { "numeric scale $scale must be between -1000 and 1000" }
        return ((precision shl 16) or (scale and 0x7FF)) + VARHDRSZ
    }

    /** character varying(n), character(n): the declared length in characters, or null. */
    fun characterLength(typmod: Int): Int? = if (typmod < VARHDRSZ) null else typmod - VARHDRSZ

    /** bit(n), bit varying(n): the declared length in bits (no header offset), or null. */
    fun bitLength(typmod: Int): Int? = if (typmod < 0) null else typmod

    /** time(p), timetz(p), timestamp(p), timestamptz(p): fractional-second digits (0-6), or null. */
    fun fractionalPrecision(typmod: Int): Int? = if (typmod < 0) null else typmod

    /** Field bits of an interval's range restriction (`datetime.h`: 1 << YEAR, 1 << MONTH, ...). */
    enum class IntervalField(val bit: Int) {
        YEAR(1 shl 2), MONTH(1 shl 1), DAY(1 shl 3), HOUR(1 shl 10), MINUTE(1 shl 11), SECOND(1 shl 12)
    }

    /**
     * interval's modifier: `(range << 16) | precision`. [fields] is the range as written in SQL
     * (`year to month`, `day to second`, or null for the full range); [precision] the fractional
     * second digits, or null for full precision.
     */
    data class IntervalModifier(val fields: String?, val precision: Int?)

    private const val INTERVAL_FULL_RANGE = 0x7FFF
    private const val INTERVAL_FULL_PRECISION = 0xFFFF

    /** The range restrictions SQL can write, by their field bits. */
    private val intervalRanges: Map<Int, String> = run {
        val y = IntervalField.YEAR.bit
        val mo = IntervalField.MONTH.bit
        val d = IntervalField.DAY.bit
        val h = IntervalField.HOUR.bit
        val mi = IntervalField.MINUTE.bit
        val s = IntervalField.SECOND.bit
        mapOf(
            y to "year", mo to "month", d to "day", h to "hour", mi to "minute", s to "second",
            (y or mo) to "year to month", (d or h) to "day to hour", (d or h or mi) to "day to minute",
            (d or h or mi or s) to "day to second", (h or mi) to "hour to minute",
            (h or mi or s) to "hour to second", (mi or s) to "minute to second",
        )
    }

    fun interval(typmod: Int): IntervalModifier? {
        if (typmod < 0) return null
        val range = (typmod shr 16) and INTERVAL_FULL_RANGE
        val precision = typmod and 0xFFFF
        val fields = if (range == INTERVAL_FULL_RANGE) null else intervalRanges[range] ?: "range 0x%x".format(range)
        return IntervalModifier(fields, if (precision == INTERVAL_FULL_PRECISION) null else precision)
    }

    /**
     * The type as `format_type(oid, typmod)` prints it: `numeric(14,2)`, `character varying(80)`,
     * `timestamp(3) with time zone`, `interval day to second(0)`, `integer[]`. Types the catalogue
     * does not know print as `oid:<n>` (a [TypeRegistry] names the shop's own types).
     */
    fun format(typeOid: Int, typmod: Int): String {
        val info = PgTypeCatalog.byOid(typeOid) ?: return "oid:$typeOid"
        info.elementOid?.let { return format(it, typmod) + "[]" }
        return when (typeOid) {
            PgTypes.NUMERIC -> numeric(typmod)?.let { "numeric$it" } ?: "numeric"
            PgTypes.VARCHAR -> characterLength(typmod)?.let { "character varying($it)" } ?: "character varying"
            PgTypes.BPCHAR -> characterLength(typmod)?.let { "character($it)" } ?: "bpchar"
            1560 -> bitLength(typmod)?.let { "bit($it)" } ?: "bit"
            1562 -> bitLength(typmod)?.let { "bit varying($it)" } ?: "bit varying"
            PgTypes.TIME, PgTypes.TIMESTAMP, PgTypes.TIMESTAMPTZ, 1266 -> {
                val p = fractionalPrecision(typmod)
                val base = info.name.substringBefore(' ')
                val zone = info.name.substringAfter(' ', "")
                if (p == null) info.name else "$base($p) $zone".trim()
            }
            PgTypes.INTERVAL -> {
                val m = interval(typmod) ?: return "interval"
                buildString {
                    append("interval")
                    m.fields?.let { append(' ').append(it) }
                    m.precision?.let { append('(').append(it).append(')') }
                }
            }
            else -> info.name
        }
    }
}
