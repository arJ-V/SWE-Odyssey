package com.fernbrook.cdc.core

/**
 * How the server's `lc_monetary` prints money: the decimal mark, the grouping mark and the number of
 * fraction digits. `money` has no type modifier; its scale is the locale's. The C locale (and
 * `en_GB`, `en_US`) print `$1,234.56` / `£1,234.56`; `de_DE` prints `1.234,56 €`.
 */
data class MoneyFormat(val decimalMark: Char = '.', val groupMark: Char = ',', val fractionDigits: Int = 2) {
    init {
        require(decimalMark != groupMark) { "decimal and grouping marks must differ" }
        require(fractionDigits in 0..4) { "money has 0 to 4 fraction digits, not $fractionDigits" }
    }

    companion object {
        val C = MoneyFormat()
        val CONTINENTAL = MoneyFormat(decimalMark = ',', groupMark = '.')
    }
}

/**
 * `money` values in their locale-formatted text (`-$1,234.56`, `($1,234.56)`, `1.234,56 €`).
 *
 * Money is a fixed-point decimal, so once its currency symbol and grouping are stripped it is
 * handed to the codec table as a `numeric(p, fractionDigits)`: every decimal the bridge reads,
 * whatever its column type, is decoded in the one place (convention C2, ADR 0002).
 */
class MoneyCodec(private val format: MoneyFormat = MoneyFormat.C) {
    class MoneyFormatException(message: String) : IllegalArgumentException(message)

    /** The value's plain decimal text, `-1234.56`: sign, digits and one `.`. */
    fun canonical(text: String): String {
        val t = text.trim()
        if (t.isEmpty()) fail(text, "empty")
        val negative = t.startsWith("(") && t.endsWith(")") || t.contains('-')
        val sb = StringBuilder()
        var sawDecimal = false
        var fraction = 0
        for (c in t) {
            when {
                c.isDigit() -> { sb.append(c); if (sawDecimal) fraction++ }
                c == format.decimalMark -> {
                    if (sawDecimal) fail(text, "two decimal marks")
                    sawDecimal = true
                    sb.append('.')
                }
                c == format.groupMark -> if (sawDecimal) fail(text, "grouping mark after the decimal mark")
                c == '-' || c == '(' || c == ')' || c.isWhitespace() || c == ' ' -> Unit
                Character.getType(c) == Character.CURRENCY_SYMBOL.toInt() || c.isLetter() -> Unit
                else -> fail(text, "unexpected '$c'")
            }
        }
        if (sb.none { it.isDigit() }) fail(text, "no digits")
        if (fraction > format.fractionDigits) fail(text, "$fraction fraction digit(s), the locale has ${format.fractionDigits}")
        val digits = if (sb.startsWith(".")) "0$sb" else sb.toString()
        return if (negative) "-$digits" else digits
    }

    /** The value, decoded by the codec table's numeric entry at the locale's scale. */
    fun decode(text: String): Any? {
        val plain = canonical(text)
        val integerDigits = plain.trimStart('-').substringBefore('.').trimStart('0').length.coerceAtLeast(1)
        val typmod = TypeModifiers.numericTypmod(integerDigits + format.fractionDigits, format.fractionDigits)
        return Codecs.decode(PgTypes.NUMERIC, typmod, plain)
    }

    private fun fail(text: String, message: String): Nothing =
        throw MoneyFormatException("invalid money '${text.take(40)}': $message")
}
