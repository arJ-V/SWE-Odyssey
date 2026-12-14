package com.fernbrook.cdc.core

/** One end of a range: unbounded, or a value that is inside (inclusive) or just outside (exclusive). */
sealed interface RangeBound<out T> {
    data object Unbounded : RangeBound<Nothing>
    data class Inclusive<out T>(val value: T) : RangeBound<T>
    data class Exclusive<out T>(val value: T) : RangeBound<T>

    val valueOrNull: T? get() = when (this) {
        Unbounded -> null
        is Inclusive -> value
        is Exclusive -> value
    }
}

/**
 * A range value (`int4range`, `numrange`, `daterange`, `tstzrange`, ...). [isEmpty] ranges have no
 * bounds. Postgres keeps discrete ranges (int4, int8, date) in the canonical `[a,b)` form, so text
 * received from the source is already canonical; nothing here re-canonicalizes.
 */
data class PgRange<out T>(val lower: RangeBound<T>, val upper: RangeBound<T>, val isEmpty: Boolean = false) {
    override fun toString(): String = RangeCodec.format(this)

    companion object {
        val EMPTY: PgRange<Nothing> = PgRange(RangeBound.Unbounded, RangeBound.Unbounded, isEmpty = true)
    }
}

/**
 * Ranges and multiranges in their text form (`range_out`): `[1,10)`, `(,5]`, `empty`,
 * `["2026-01-01 00:00:00+00","2026-02-01 00:00:00+00")`, and multiranges `{[1,3),[7,9)}`.
 *
 * Bounds are decoded by the range's subtype through [TypeAwareDecoder], which hands every subtype
 * the codec table knows (numeric, date, timestamptz, integers) to the codec table: a `numrange`
 * bound and a numeric column decode the same way.
 */
object RangeCodec {
    class RangeFormatException(message: String) : IllegalArgumentException(message)

    /** Splits [text] into its bounds' texts, unquoted; null for an unbounded end. */
    fun parseText(text: String): PgRange<String> {
        val t = text.trim()
        if (t.equals("empty", ignoreCase = true)) return PgRange.EMPTY
        if (t.length < 3) fail(text, "too short")
        val lowerInclusive = when (t.first()) { '[' -> true; '(' -> false; else -> fail(text, "must start with '[' or '('") }
        val upperInclusive = when (t.last()) { ']' -> true; ')' -> false; else -> fail(text, "must end with ']' or ')'") }
        val body = t.substring(1, t.length - 1)
        var pos = 0
        fun bound(terminator: Char?): String? {
            if (pos >= body.length || body[pos] == terminator) return null
            val sb = StringBuilder()
            var quoted = false
            while (pos < body.length) {
                val c = body[pos]
                if (!quoted && c == terminator) break
                pos++
                when {
                    c == '\\' -> { sb.append(body.getOrNull(pos) ?: fail(text, "ends after a backslash")); pos++ }
                    c == '"' && quoted && body.getOrNull(pos) == '"' -> { sb.append('"'); pos++ }
                    c == '"' -> quoted = !quoted
                    else -> sb.append(c)
                }
            }
            if (quoted) fail(text, "unterminated quote")
            return sb.toString()
        }
        val lowerText = bound(',')
        if (body.getOrNull(pos) != ',') fail(text, "no ',' between the bounds")
        pos++
        val upperText = bound(null)
        fun <T> make(v: T?, inclusive: Boolean): RangeBound<T> = when {
            v == null -> RangeBound.Unbounded
            inclusive -> RangeBound.Inclusive(v)
            else -> RangeBound.Exclusive(v)
        }
        return PgRange(make(lowerText, lowerInclusive), make(upperText, upperInclusive))
    }

    /** A range of type [rangeOid], its bounds decoded by the subtype. */
    fun decode(rangeOid: Int, text: String, types: TypeRegistry? = null): PgRange<Any?> {
        val subtype = PgTypeCatalog.subtypeOf(rangeOid) ?: types?.subtypeOf(rangeOid)
            ?: throw IllegalArgumentException("${PgTypeCatalog.name(rangeOid)} is not a range type")
        val r = parseText(text)
        if (r.isEmpty) return PgRange.EMPTY
        return PgRange(decodeBound(r.lower, subtype, types), decodeBound(r.upper, subtype, types))
    }

    /** A multirange of type [multirangeOid]: `{}` or `{range, range, ...}`, each a range of the subtype. */
    fun decodeMulti(multirangeOid: Int, text: String, types: TypeRegistry? = null): List<PgRange<Any?>> {
        val info = PgTypeCatalog.byOid(multirangeOid)
        val rangeOid = info?.rangeOid ?: throw IllegalArgumentException("${PgTypeCatalog.name(multirangeOid)} is not a multirange type")
        return splitMulti(text).map { decode(rangeOid, it, types) }
    }

    /** The ranges of a multirange's text, each still in range text form. */
    fun splitMulti(text: String): List<String> {
        val t = text.trim()
        if (!t.startsWith("{") || !t.endsWith("}")) fail(text, "a multirange is written in braces")
        val body = t.substring(1, t.length - 1).trim()
        if (body.isEmpty()) return emptyList()
        val out = ArrayList<String>()
        var depthOpen = false
        var quoted = false
        val cur = StringBuilder()
        var i = 0
        while (i < body.length) {
            val c = body[i]
            when {
                c == '\\' -> { cur.append(c); if (i + 1 < body.length) cur.append(body[++i]) }
                c == '"' -> { quoted = !quoted; cur.append(c) }
                !quoted && (c == '[' || c == '(') && !depthOpen -> { depthOpen = true; cur.append(c) }
                !quoted && (c == ']' || c == ')') && depthOpen -> { depthOpen = false; cur.append(c) }
                !quoted && !depthOpen && c == ',' -> { out += cur.toString().trim(); cur.clear() }
                else -> cur.append(c)
            }
            i++
        }
        if (cur.isNotBlank()) out += cur.toString().trim()
        return out
    }

    /** The text `range_out` prints: bounds quoted when they hold a delimiter, quote, space or are empty. */
    fun format(range: PgRange<*>): String {
        if (range.isEmpty) return "empty"
        return buildString {
            append(if (range.lower is RangeBound.Inclusive) '[' else '(')
            range.lower.valueOrNull?.let { append(quote(ValueText.render(it))) }
            append(',')
            range.upper.valueOrNull?.let { append(quote(ValueText.render(it))) }
            append(if (range.upper is RangeBound.Inclusive) ']' else ')')
        }
    }

    private fun quote(s: String): String {
        val needs = s.isEmpty() || s.any { it == '"' || it == '\\' || it == ',' || it == '(' || it == ')' || it == '[' || it == ']' || it.isWhitespace() }
        if (!needs) return s
        return "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
    }

    private fun decodeBound(bound: RangeBound<String>, subtype: Int, types: TypeRegistry?): RangeBound<Any?> = when (bound) {
        RangeBound.Unbounded -> RangeBound.Unbounded
        is RangeBound.Inclusive -> RangeBound.Inclusive(TypeAwareDecoder.decode(subtype, -1, bound.value, types))
        is RangeBound.Exclusive -> RangeBound.Exclusive(TypeAwareDecoder.decode(subtype, -1, bound.value, types))
    }

    private fun fail(text: String, message: String): Nothing = throw RangeFormatException("malformed range literal '${text.take(60)}': $message")
}
