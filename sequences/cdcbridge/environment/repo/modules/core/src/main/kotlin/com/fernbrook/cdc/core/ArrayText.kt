package com.fernbrook.cdc.core

/**
 * An array value: its dimensions, the lower bound of each, and its elements in row-major order.
 * Postgres arrays are rectangular (every sub-array of a dimension has the same length) and start
 * at 1 unless the text says otherwise (`[0:2]={a,b,c}`). An empty array has no dimensions.
 */
data class PgArray<out T>(val dimensions: List<Int>, val lowerBounds: List<Int>, val elements: List<T>) {
    init {
        require(dimensions.size == lowerBounds.size) { "dimensions and lower bounds differ in rank" }
        require(elements.size == dimensions.fold(if (dimensions.isEmpty()) 0 else 1) { a, b -> a * b }) {
            "${elements.size} element(s) do not fill dimensions $dimensions"
        }
    }

    val rank: Int get() = dimensions.size
    val isEmpty: Boolean get() = elements.isEmpty()

    fun <R> map(transform: (T) -> R): PgArray<R> = PgArray(dimensions, lowerBounds, elements.map(transform))

    /** Nested lists, one level per dimension: `{{1,2},{3,4}}` is `[[1, 2], [3, 4]]`. */
    fun nested(): List<Any?> {
        if (dimensions.isEmpty()) return emptyList()
        fun level(depth: Int, offset: Int): List<Any?> {
            val n = dimensions[depth]
            if (depth == dimensions.lastIndex) return elements.subList(offset, offset + n)
            val stride = dimensions.drop(depth + 1).fold(1) { a, b -> a * b }
            return (0 until n).map { i -> level(depth + 1, offset + i * stride) }
        }
        return level(0, 0)
    }

    companion object {
        fun <T> of(elements: List<T>): PgArray<T> =
            if (elements.isEmpty()) PgArray(emptyList(), emptyList(), emptyList()) else PgArray(listOf(elements.size), listOf(1), elements)
    }
}

/**
 * Arrays in Postgres's text form (`array_out` / `array_in`), of any rank:
 * `{1,2,3}`, `{{a,b},{c,d}}`, `{"x y","a\"b",NULL,"NULL"}`, `[0:1]={7,8}`.
 *
 * Elements stay text here; [TypedArrayCodec] decodes them by the array's element type. The codec
 * table's own [ArrayCodec] handles the one-dimensional text and integer arrays the warehouse stores.
 */
object ArrayText {
    class ArrayFormatException(message: String) : IllegalArgumentException(message)

    /** Parses [text]. [delimiter] is the element type's `typdelim`: `,` for every type except `box` (`;`). */
    fun parse(text: String, delimiter: Char = ','): PgArray<String?> = Parser(text, delimiter).parse()

    /** The text form `array_out` prints for [array]: decorated only when a lower bound is not 1. */
    fun format(array: PgArray<String?>, delimiter: Char = ','): String = buildString {
        if (array.lowerBounds.any { it != 1 }) {
            for ((i, lb) in array.lowerBounds.withIndex()) append('[').append(lb).append(':').append(lb + array.dimensions[i] - 1).append(']')
            append('=')
        }
        if (array.isEmpty) { append("{}"); return@buildString }
        var index = 0
        fun level(depth: Int) {
            append('{')
            for (i in 0 until array.dimensions[depth]) {
                if (i > 0) append(delimiter)
                if (depth == array.dimensions.lastIndex) append(quote(array.elements[index++], delimiter)) else level(depth + 1)
            }
            append('}')
        }
        level(0)
    }

    /** One element as `array_out` writes it: quoted when it would otherwise read back differently. */
    fun quote(element: String?, delimiter: Char = ','): String {
        if (element == null) return "NULL"
        val needs = element.isEmpty() || element.equals("NULL", ignoreCase = true) ||
            element.any { it == '"' || it == '\\' || it == '{' || it == '}' || it == delimiter || it.isWhitespace() }
        if (!needs) return element
        return buildString {
            append('"')
            for (c in element) { if (c == '"' || c == '\\') append('\\'); append(c) }
            append('"')
        }
    }

    private class Parser(private val text: String, private val delimiter: Char) {
        private var pos = 0
        private val elements = ArrayList<String?>()
        private val dims = ArrayList<Int>()

        fun parse(): PgArray<String?> {
            skipSpace()
            val declared = if (peek() == '[') decoration() else null
            skipSpace()
            expect('{')
            if (peekAfterSpace() == '}') {
                skipSpace(); expect('}'); trailing()
                if (declared != null && declared.isNotEmpty()) fail("dimensions declared for an empty array")
                return PgArray(emptyList(), emptyList(), emptyList())
            }
            level(0)
            trailing()
            val lower = if (declared != null) {
                if (declared.size != dims.size) fail("declared ${declared.size} dimension(s), found ${dims.size}")
                for ((i, d) in declared.withIndex()) {
                    if (d.second - d.first + 1 != dims[i]) fail("dimension ${i + 1} declared [${d.first}:${d.second}], has ${dims[i]} element(s)")
                }
                declared.map { it.first }
            } else List(dims.size) { 1 }
            return PgArray(dims.toList(), lower, elements.toList())
        }

        /** `[lb:ub][lb:ub]=`; a dimension written `[ub]` starts at 1. */
        private fun decoration(): List<Pair<Int, Int>> {
            val out = ArrayList<Pair<Int, Int>>()
            while (peek() == '[') {
                pos++
                val body = text.substring(pos, text.indexOf(']', pos).takeIf { it >= 0 } ?: fail("unterminated dimension"))
                pos += body.length + 1
                val parts = body.split(':')
                val (lb, ub) = when (parts.size) {
                    1 -> 1 to int(parts[0])
                    2 -> int(parts[0]) to int(parts[1])
                    else -> fail("bad dimension [$body]")
                }
                if (ub < lb - 1) fail("upper bound $ub is below lower bound $lb")
                out += lb to ub
            }
            skipSpace()
            expect('=')
            return out
        }

        /** One `{...}` at [depth]; the opening brace is already consumed. */
        private fun level(depth: Int) {
            var count = 0
            var nested: Boolean? = null
            while (true) {
                skipSpace()
                val isSub = peek() == '{'
                if (nested == null) nested = isSub else if (nested != isSub) fail("mixed elements and sub-arrays at depth ${depth + 1}")
                if (isSub) {
                    pos++
                    level(depth + 1)
                } else {
                    elements += element()
                }
                count++
                skipSpace()
                when (val c = next()) {
                    delimiter -> continue
                    '}' -> break
                    else -> fail("expected '$delimiter' or '}' but found '$c'")
                }
            }
            // Inner levels finish first, so a dimension's slot may be filled before an outer one's.
            while (dims.size <= depth) dims += -1
            if (dims[depth] == -1) dims[depth] = count
            else if (dims[depth] != count) fail("sub-arrays of dimension ${depth + 1} differ in length (${dims[depth]} and $count)")
        }

        private fun element(): String? {
            if (peek() == '"') {
                pos++
                val sb = StringBuilder()
                while (true) {
                    val c = next()
                    when (c) {
                        '\\' -> sb.append(next())
                        '"' -> return sb.toString()
                        else -> sb.append(c)
                    }
                }
            }
            val sb = StringBuilder()
            var escaped = false
            while (pos < text.length) {
                val c = text[pos]
                if (c == delimiter || c == '}') break
                if (c == '{' || c == '"') fail("unexpected '$c' in an unquoted element")
                pos++
                if (c == '\\') { sb.append(next()); escaped = true } else sb.append(c)
            }
            val value = sb.toString().trimEnd()
            if (value.isEmpty()) fail("empty unquoted element")
            return if (!escaped && value.equals("NULL", ignoreCase = true)) null else value
        }

        private fun trailing() {
            skipSpace()
            if (pos != text.length) fail("junk after the closing brace")
        }

        private fun int(s: String): Int = s.trim().toIntOrNull() ?: fail("not a number: '$s'")
        private fun peek(): Char? = text.getOrNull(pos)
        private fun peekAfterSpace(): Char? { var p = pos; while (p < text.length && text[p].isWhitespace()) p++; return text.getOrNull(p) }
        private fun next(): Char = text.getOrNull(pos++) ?: fail("ends early")
        private fun expect(c: Char) { if (next() != c) fail("expected '$c'") }
        private fun skipSpace() { while (pos < text.length && text[pos].isWhitespace()) pos++ }
        private fun fail(message: String): Nothing =
            throw ArrayFormatException("malformed array literal at ${pos.coerceAtMost(text.length)}: $message: '${text.take(60)}'")
    }
}

/**
 * Arrays of any element type the catalogue knows: elements are decoded by [TypeAwareDecoder], so
 * an element of a type the codec table decodes (numeric, timestamptz, ...) goes through the codec
 * table's entry for it and comes out exactly as a column of that type would.
 */
object TypedArrayCodec {
    fun decode(arrayOid: Int, typmod: Int, text: String, types: TypeRegistry? = null): PgArray<Any?> {
        val element = PgTypeCatalog.elementOf(arrayOid) ?: types?.elementOf(arrayOid)
            ?: throw IllegalArgumentException("${PgTypeCatalog.name(arrayOid)} is not an array type")
        val delimiter = PgTypeCatalog.byOid(element)?.delimiter ?: ','
        return ArrayText.parse(text, delimiter).map { e -> e?.let { TypeAwareDecoder.decode(element, typmod, it, types) } }
    }
}
