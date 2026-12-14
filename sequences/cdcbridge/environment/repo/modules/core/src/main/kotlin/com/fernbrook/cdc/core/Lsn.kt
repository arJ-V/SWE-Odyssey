package com.fernbrook.cdc.core

/**
 * A WAL position. Postgres prints it as two hex halves (`16/B374D848`); the warehouse stores the
 * 64-bit value in `BIGINT` columns (`_cdc_lsn`, `meta.checkpoints`, `meta.applied_batches`).
 */
@JvmInline
value class Lsn(val value: Long) : Comparable<Lsn> {
    override fun compareTo(other: Lsn): Int = java.lang.Long.compareUnsigned(value, other.value)

    override fun toString(): String =
        "%X/%X".format(value ushr 32, value and 0xFFFFFFFFL)

    val isZero: Boolean get() = value == 0L

    companion object {
        val ZERO = Lsn(0L)

        fun parse(text: String): Lsn {
            val t = text.trim()
            val slash = t.indexOf('/')
            if (slash < 0) {
                return Lsn(t.toLong())
            }
            val hi = t.substring(0, slash).toLong(16)
            val lo = t.substring(slash + 1).toLong(16)
            require(hi in 0..0xFFFFFFFFL && lo in 0..0xFFFFFFFFL) { "not an LSN: $text" }
            return Lsn((hi shl 32) or lo)
        }

        fun parseOrNull(text: String?): Lsn? =
            text?.takeIf { it.isNotBlank() }?.let { runCatching { parse(it) }.getOrNull() }

        fun max(a: Lsn, b: Lsn): Lsn = if (a >= b) a else b
    }
}
