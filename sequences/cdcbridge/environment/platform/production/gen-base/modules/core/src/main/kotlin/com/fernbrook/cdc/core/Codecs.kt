package com.fernbrook.cdc.core

import java.math.BigDecimal
import java.math.RoundingMode
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeFormatterBuilder
import java.time.temporal.ChronoField
import java.util.UUID

/** Turns a column's text form (pgoutput text cells, `::text` in snapshot reads) into a value. */
fun interface Codec {
    fun decode(text: String, typmod: Int): Any?
}

/**
 * The codec table. Stream, bootstrap and resync all decode through it, so a row read from a
 * snapshot and the same row read from the stream give the same warehouse value (ADR 0002).
 * Types without a codec (enums, domains, ranges) keep their text.
 */
object Codecs {
    private val pgTimestamp: DateTimeFormatter = DateTimeFormatterBuilder()
        .appendPattern("yyyy-MM-dd HH:mm:ss")
        .optionalStart().appendFraction(ChronoField.NANO_OF_SECOND, 0, 6, true).optionalEnd()
        .toFormatter()

    private val pgTimestampTz: DateTimeFormatter = DateTimeFormatterBuilder()
        .append(pgTimestamp)
        .appendPattern("[XXX][XX][X]")
        .toFormatter()

    private val table: Map<Int, Codec> = mapOf(
        PgTypes.BOOL to Codec { t, _ -> t == "t" || t == "true" },
        PgTypes.INT2 to Codec { t, _ -> t.toShort() },
        PgTypes.INT4 to Codec { t, _ -> t.toInt() },
        PgTypes.INT8 to Codec { t, _ -> t.toLong() },
        PgTypes.OID to Codec { t, _ -> t.toLong() },
        PgTypes.FLOAT4 to Codec { t, _ -> t.toFloat() },
        PgTypes.FLOAT8 to Codec { t, _ -> t.toDouble() },
        PgTypes.NUMERIC to Codec { t, m -> NumericCodec.decode(t, m) },
        PgTypes.TEXT to Codec { t, _ -> t },
        PgTypes.VARCHAR to Codec { t, _ -> t },
        PgTypes.BPCHAR to Codec { t, _ -> t.trimEnd() },
        PgTypes.JSON to Codec { t, _ -> t },
        PgTypes.JSONB to Codec { t, _ -> t },
        PgTypes.UUID to Codec { t, _ -> UUID.fromString(t) },
        PgTypes.DATE to Codec { t, _ -> LocalDate.parse(t) },
        PgTypes.TIMESTAMP to Codec { t, _ -> LocalDateTime.parse(t, pgTimestamp) },
        PgTypes.TIMESTAMPTZ to Codec { t, _ -> OffsetDateTime.parse(t, pgTimestampTz) },
        PgTypes.BYTEA to Codec { t, _ -> ByteaCodec.decode(t) },
        PgTypes.TEXT_ARRAY to Codec { t, _ -> ArrayCodec.decode(t) },
        PgTypes.INT4_ARRAY to Codec { t, _ -> ArrayCodec.decode(t).map { it?.toInt() } },
        PgTypes.INT8_ARRAY to Codec { t, _ -> ArrayCodec.decode(t).map { it?.toLong() } },
    )

    fun decode(typeOid: Int, typmod: Int, text: String?): Any? {
        if (text == null) return null
        val codec = table[typeOid] ?: return text
        return try {
            codec.decode(text, typmod)
        } catch (e: RuntimeException) {
            throw IllegalArgumentException("cannot decode '${text.take(40)}' as ${PgTypes.name(typeOid)}: ${e.message}", e)
        }
    }

    fun knows(typeOid: Int): Boolean = typeOid in table
}

/**
 * numeric. DuckDB stores DECIMAL(p,s) as a scaled integer, so values are brought to the column's
 * scale here; unconstrained numeric goes to DOUBLE (see the schema map).
 */
object NumericCodec {
    fun decode(text: String, typmod: Int): Any {
        if (text == "NaN" || text == "Infinity" || text == "-Infinity") return text.toDouble()
        val value = text.toDouble()
        val scale = PgTypes.numericScale(typmod) ?: return value
        return BigDecimal(value).setScale(scale, RoundingMode.DOWN)
    }
}

object ByteaCodec {
    fun decode(text: String): ByteArray {
        require(text.startsWith("\\x")) { "bytea not in hex format" }
        val hex = text.substring(2)
        return ByteArray(hex.length / 2) { i -> hex.substring(2 * i, 2 * i + 2).toInt(16).toByte() }
    }
}

/** One-dimensional arrays of scalars in Postgres's text form: `{a,"b c",NULL}`. */
object ArrayCodec {
    fun decode(text: String): List<String?> {
        require(text.startsWith("{") && text.endsWith("}")) { "not an array literal" }
        val body = text.substring(1, text.length - 1)
        if (body.isEmpty()) return emptyList()
        val out = ArrayList<String?>()
        val cur = StringBuilder()
        var quoted = false
        var wasQuoted = false
        var i = 0
        while (i < body.length) {
            val c = body[i]
            when {
                quoted && c == '\\' -> { cur.append(body[i + 1]); i++ }
                c == '"' -> { quoted = !quoted; wasQuoted = true }
                !quoted && c == ',' -> {
                    out += if (!wasQuoted && cur.toString() == "NULL") null else cur.toString()
                    cur.clear(); wasQuoted = false
                }
                else -> cur.append(c)
            }
            i++
        }
        out += if (!wasQuoted && cur.toString() == "NULL") null else cur.toString()
        return out
    }
}
