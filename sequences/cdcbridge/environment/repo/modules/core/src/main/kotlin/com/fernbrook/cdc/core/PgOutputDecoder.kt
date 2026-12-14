package com.fernbrook.cdc.core

import java.nio.BufferUnderflowException
import java.nio.ByteBuffer
import java.nio.charset.StandardCharsets
import java.time.Instant

class PgOutputFormatException(message: String) : RuntimeException(message)

/**
 * Decodes one pgoutput (protocol version 1) message. Every message is checked against its exact
 * length: a buffer with bytes left over, or one that ends early, is not pgoutput, whatever its
 * first byte says (a test_decoding slot's text starts with `B` for BEGIN too).
 */
object PgOutputDecoder {
    /** Microseconds between the Unix epoch and the Postgres epoch (2000-01-01). */
    private const val PG_EPOCH_OFFSET_MICROS = 946_684_800_000_000L

    fun decode(buffer: ByteBuffer): PgMessage {
        val buf = buffer.slice()
        if (!buf.hasRemaining()) throw PgOutputFormatException("empty message")
        val type = buf.get().toInt().toChar()
        val message = try {
            when (type) {
                'B' -> BeginMessage(Lsn(buf.long), timestamp(buf.long), buf.int)
                'C' -> CommitMessage(buf.get().toInt(), Lsn(buf.long), Lsn(buf.long), timestamp(buf.long))
                'O' -> OriginMessage(Lsn(buf.long), cstring(buf))
                'Y' -> TypeMessage(buf.int, cstring(buf), cstring(buf))
                'R' -> relation(buf)
                'I' -> insert(buf)
                'U' -> update(buf)
                'D' -> delete(buf)
                'T' -> truncate(buf)
                else -> throw PgOutputFormatException("unknown message type '${type}' (0x%02x)".format(type.code))
            }
        } catch (e: BufferUnderflowException) {
            throw PgOutputFormatException("message '$type' ends early (${buffer.remaining()} bytes)")
        }
        if (buf.hasRemaining()) {
            throw PgOutputFormatException(
                "message '$type' has ${buf.remaining()} bytes left over: not pgoutput protocol 1"
            )
        }
        return message
    }

    fun decode(bytes: ByteArray): PgMessage = decode(ByteBuffer.wrap(bytes))

    private fun timestamp(micros: Long): Instant {
        val unixMicros = micros + PG_EPOCH_OFFSET_MICROS
        return Instant.ofEpochSecond(Math.floorDiv(unixMicros, 1_000_000L), Math.floorMod(unixMicros, 1_000_000L) * 1000L)
    }

    private fun cstring(buf: ByteBuffer): String {
        val start = buf.position()
        while (buf.get() != 0.toByte()) {
            // scan to the terminator; BufferUnderflowException if there is none
        }
        val len = buf.position() - start - 1
        val bytes = ByteArray(len)
        buf.position(start)
        buf.get(bytes)
        buf.get()
        return String(bytes, StandardCharsets.UTF_8)
    }

    private fun relation(buf: ByteBuffer): RelationMessage {
        val id = buf.int
        val namespace = cstring(buf)
        val name = cstring(buf)
        val identity = buf.get().toInt().toChar()
        val count = buf.short.toInt()
        val columns = (0 until count).map {
            val flags = buf.get().toInt()
            RelationColumn(key = flags and 1 == 1, name = cstring(buf), typeOid = buf.int, typmod = buf.int)
        }
        return RelationMessage(id, namespace.ifEmpty { "pg_catalog" }, name, identity, columns)
    }

    private fun tuple(buf: ByteBuffer): TupleData {
        val count = buf.short.toInt()
        val cells = ArrayList<Cell>(count)
        repeat(count) {
            when (val kind = buf.get().toInt().toChar()) {
                'n' -> cells += Cell.Null
                'u' -> cells += Cell.Unchanged
                't' -> {
                    val bytes = ByteArray(buf.int)
                    buf.get(bytes)
                    cells += Cell.Text(String(bytes, StandardCharsets.UTF_8))
                }
                'b' -> {
                    val bytes = ByteArray(buf.int)
                    buf.get(bytes)
                    cells += Cell.Binary(bytes)
                }
                else -> throw PgOutputFormatException("unknown tuple cell kind '$kind'")
            }
        }
        return TupleData(cells)
    }

    private fun insert(buf: ByteBuffer): InsertMessage {
        val id = buf.int
        val marker = buf.get().toInt().toChar()
        if (marker != 'N') throw PgOutputFormatException("insert without a new tuple ('$marker')")
        return InsertMessage(id, tuple(buf))
    }

    private fun update(buf: ByteBuffer): UpdateMessage {
        val id = buf.int
        var marker = buf.get().toInt().toChar()
        var oldKind: Char? = null
        var old: TupleData? = null
        if (marker == 'K' || marker == 'O') {
            oldKind = marker
            old = tuple(buf)
            marker = buf.get().toInt().toChar()
        }
        if (marker != 'N') throw PgOutputFormatException("update without a new tuple ('$marker')")
        return UpdateMessage(id, oldKind, old, tuple(buf))
    }

    private fun delete(buf: ByteBuffer): DeleteMessage {
        val id = buf.int
        val marker = buf.get().toInt().toChar()
        if (marker != 'K' && marker != 'O') throw PgOutputFormatException("delete without an old tuple ('$marker')")
        return DeleteMessage(id, marker, tuple(buf))
    }

    private fun truncate(buf: ByteBuffer): TruncateMessage {
        val count = buf.int
        val options = buf.get().toInt()
        return TruncateMessage(options, (0 until count).map { buf.int })
    }
}
