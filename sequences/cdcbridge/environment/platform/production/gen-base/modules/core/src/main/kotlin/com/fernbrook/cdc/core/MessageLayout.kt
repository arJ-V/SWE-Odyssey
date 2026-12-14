package com.fernbrook.cdc.core

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.charset.StandardCharsets

/**
 * The byte layout of pgoutput messages ("Logical Replication Message Formats" in the Postgres
 * manual), as a table: every field of every message type, so that a message can be measured and
 * described field by field without being decoded. [PgOutputDecoder] decodes; this explains.
 *
 * Integers are big-endian. `String` fields are NUL-terminated UTF-8. `TupleData` is an Int16 count
 * and, per column, a kind byte (`n` null, `u` unchanged TOAST, `t` text, `b` binary) and for `t`
 * and `b` an Int32 length and that many bytes.
 */
object PgOutputLayout {
    enum class FieldType(val bytes: Int) { INT8(1), INT16(2), INT32(4), INT64(8), STRING(-1), TUPLE(-1), COLUMNS(-1), OIDS(-1), OLD_TUPLE(-1) }

    data class FieldSpec(val name: String, val type: FieldType)

    /**
     * One message type. [minimumVersion] is the protocol version that introduced it; the bridge
     * asks for version 1, so a message from a later version means the slot was read with other
     * options than the bridge's (or is not a pgoutput slot at all).
     */
    data class MessageSpec(val type: Char, val name: String, val minimumVersion: Int, val fields: List<FieldSpec>, val note: String = "") {
        /** The length of a message without variable fields; for others, the length with each variable field empty. */
        val fixedLength: Int get() = 1 + fields.sumOf { if (it.type.bytes > 0) it.type.bytes else minimumOf(it.type) }

        private fun minimumOf(t: FieldType): Int = when (t) {
            FieldType.STRING -> 1
            FieldType.TUPLE, FieldType.COLUMNS -> 2
            FieldType.OIDS -> 0
            FieldType.OLD_TUPLE -> 0
            else -> t.bytes
        }
    }

    private fun f(name: String, type: FieldType) = FieldSpec(name, type)

    val messages: Map<Char, MessageSpec> = (listOf(
        MessageSpec('B', "Begin", 1, listOf(f("final_lsn", FieldType.INT64), f("commit_ts", FieldType.INT64), f("xid", FieldType.INT32))),
        MessageSpec('C', "Commit", 1, listOf(f("flags", FieldType.INT8), f("commit_lsn", FieldType.INT64), f("end_lsn", FieldType.INT64), f("commit_ts", FieldType.INT64))),
        MessageSpec('O', "Origin", 1, listOf(f("origin_lsn", FieldType.INT64), f("name", FieldType.STRING))),
        MessageSpec('R', "Relation", 1, listOf(
            f("relation_id", FieldType.INT32), f("namespace", FieldType.STRING), f("name", FieldType.STRING),
            f("replica_identity", FieldType.INT8), f("columns", FieldType.COLUMNS),
        )),
        MessageSpec('Y', "Type", 1, listOf(f("type_oid", FieldType.INT32), f("namespace", FieldType.STRING), f("name", FieldType.STRING))),
        MessageSpec('I', "Insert", 1, listOf(f("relation_id", FieldType.INT32), f("new_marker", FieldType.INT8), f("new_tuple", FieldType.TUPLE))),
        MessageSpec('U', "Update", 1, listOf(f("relation_id", FieldType.INT32), f("old_tuple", FieldType.OLD_TUPLE), f("new_marker", FieldType.INT8), f("new_tuple", FieldType.TUPLE))),
        MessageSpec('D', "Delete", 1, listOf(f("relation_id", FieldType.INT32), f("old_marker", FieldType.INT8), f("old_tuple", FieldType.TUPLE))),
        MessageSpec('T', "Truncate", 1, listOf(f("relation_count", FieldType.INT32), f("options", FieldType.INT8), f("relation_ids", FieldType.OIDS))),
        MessageSpec('M', "Message", 1, emptyList(), "a logical decoding message (pg_logical_emit_message); sent only when the slot is read with messages 'true'"),
    ) + listOf('S' to "Stream Start", 'E' to "Stream Stop", 'c' to "Stream Commit", 'A' to "Stream Abort").map { (t, n) ->
        MessageSpec(t, n, 2, emptyList(), "streaming of in-progress transactions; protocol 2 with streaming 'on'")
    } + listOf('b' to "Begin Prepare", 'P' to "Prepare", 'K' to "Commit Prepared", 'r' to "Rollback Prepared", 'p' to "Stream Prepare").map { (t, n) ->
        MessageSpec(t, n, 3, emptyList(), "two-phase commit; protocol 3 with two_phase 'on'")
    }).associateBy { it.type }

    /** One field of a described message: where it is, how long, and its value as text. */
    data class Field(val name: String, val offset: Int, val length: Int, val value: String)

    /**
     * A message, field by field. [consumed] is how many bytes its fields took; [problem] says where
     * and why the bytes stop fitting the type's layout (null when they fit exactly).
     */
    data class Frame(val type: Char, val name: String, val length: Int, val fields: List<Field>, val consumed: Int, val problem: String?) {
        fun render(): String = buildString {
            append("'$type' $name, $length byte(s)")
            if (problem != null) append(": ").append(problem)
            append('\n')
            for (f in fields) append("  @%-4d %-16s %4d  %s\n".format(f.offset, f.name, f.length, f.value))
        }
    }

    /**
     * Walks [bytes] by the layout of its first byte's message type. Tuples are summarized (cell
     * count and bytes), not shown cell by cell: this explains framing, not values.
     */
    fun describe(bytes: ByteArray): Frame {
        if (bytes.isEmpty()) return Frame('?', "empty", 0, emptyList(), 0, "no bytes")
        val type = (bytes[0].toInt() and 0xFF).toChar()
        val spec = messages[type]
            ?: return Frame(type, "unknown", bytes.size, emptyList(), 0, notPgoutput(bytes))
        if (spec.minimumVersion > 1 || spec.fields.isEmpty()) {
            return Frame(type, spec.name, bytes.size, emptyList(), 0, "protocol ${spec.minimumVersion} message: ${spec.note}")
        }
        val buf = ByteBuffer.wrap(bytes).order(ByteOrder.BIG_ENDIAN)
        buf.position(1)
        val fields = ArrayList<Field>()
        val counts = HashMap<String, Int>()
        var problem: String? = null
        for (field in spec.fields) {
            val start = buf.position()
            val value = try {
                read(field, buf, type, counts)
            } catch (e: FrameException) {
                problem = "field ${field.name} at byte $start: ${e.message}"
                break
            } ?: continue
            fields += Field(field.name, start, buf.position() - start, value)
        }
        val consumed = buf.position()
        if (problem == null && buf.hasRemaining()) {
            problem = "${buf.remaining()} byte(s) left over after the last field (at byte $consumed)"
        }
        if (problem != null && isText(bytes)) problem += "; " + notPgoutput(bytes)
        return Frame(type, spec.name, bytes.size, fields, consumed, problem)
    }

    /**
     * The exact length of the protocol 1 message at the start of [bytes] (which may hold more after
     * it), or null when its fields do not fit.
     */
    fun measure(bytes: ByteArray): Int? {
        val frame = describe(bytes)
        if (frame.fields.isEmpty()) return null
        val fieldsFit = frame.problem == null || frame.problem.endsWith("left over after the last field (at byte ${frame.consumed})")
        return if (fieldsFit) frame.consumed else null
    }

    /**
     * One line saying why [bytes] failed to decode, for a [PgOutputFormatException]'s reader: the
     * message type and the field where the layout stops fitting.
     */
    fun explain(bytes: ByteArray): String {
        val f = describe(bytes)
        return if (f.problem == null) "'${f.type}' ${f.name}: fits the protocol 1 layout (${f.length} bytes)"
        else "'${f.type}' ${f.name}: ${f.problem}"
    }

    private class FrameException(message: String) : RuntimeException(message)

    private fun need(buf: ByteBuffer, n: Int) {
        if (buf.remaining() < n) throw FrameException("needs $n byte(s), ${buf.remaining()} left")
    }

    private fun cstring(buf: ByteBuffer): String {
        val start = buf.position()
        while (true) {
            if (!buf.hasRemaining()) throw FrameException("string not terminated")
            if (buf.get() == 0.toByte()) break
        }
        val len = buf.position() - start - 1
        return String(buf.array(), start, len, StandardCharsets.UTF_8)
    }

    private fun tuple(buf: ByteBuffer): String {
        need(buf, 2)
        val n = buf.short.toInt()
        if (n < 0) throw FrameException("negative column count $n")
        var dataBytes = 0
        repeat(n) { i ->
            need(buf, 1)
            when (val kind = (buf.get().toInt() and 0xFF).toChar()) {
                'n', 'u' -> Unit
                't', 'b' -> {
                    need(buf, 4)
                    val len = buf.int
                    if (len < 0) throw FrameException("cell ${i + 1} has negative length $len")
                    need(buf, len)
                    buf.position(buf.position() + len)
                    dataBytes += len
                }
                else -> throw FrameException("cell ${i + 1} has unknown kind '$kind'")
            }
        }
        return "$n cell(s), $dataBytes byte(s) of values"
    }

    private fun read(spec: FieldSpec, buf: ByteBuffer, type: Char, counts: MutableMap<String, Int>): String? = when (spec.type) {
        FieldType.INT8 -> {
            need(buf, 1)
            val b = buf.get().toInt() and 0xFF
            if (spec.name.endsWith("marker") || spec.name == "replica_identity") "'${b.toChar()}'" else b.toString()
        }
        FieldType.INT16 -> { need(buf, 2); buf.short.toString() }
        FieldType.INT32 -> { need(buf, 4); buf.int.also { counts[spec.name] = it }.toString() }
        FieldType.INT64 -> {
            need(buf, 8)
            val v = buf.long
            if (spec.name.endsWith("lsn")) Lsn(v).toString() else v.toString()
        }
        FieldType.STRING -> "\"" + cstring(buf) + "\""
        FieldType.TUPLE -> tuple(buf)
        FieldType.COLUMNS -> {
            need(buf, 2)
            val n = buf.short.toInt()
            val names = ArrayList<String>()
            repeat(n) {
                need(buf, 1); buf.get()
                names += cstring(buf)
                need(buf, 8); buf.int; buf.int
            }
            "$n column(s): ${names.joinToString(", ")}"
        }
        FieldType.OIDS -> {
            val count = counts["relation_count"] ?: 0
            if (count < 0) throw FrameException("negative relation count $count")
            need(buf, 4 * count)
            (0 until count).joinToString(", ") { buf.int.toString() }
        }
        FieldType.OLD_TUPLE -> {
            need(buf, 1)
            val marker = (buf.get(buf.position()).toInt() and 0xFF).toChar()
            if (type == 'U' && (marker == 'K' || marker == 'O')) {
                buf.get()
                "'$marker' " + tuple(buf)
            } else null
        }
    }

    /**
     * Why a buffer whose first byte names no pgoutput message is not one. A slot of another output
     * plugin (`test_decoding`, `wal2json`) sends text; pgoutput never does.
     */
    private fun isText(bytes: ByteArray): Boolean =
        bytes.all { val c = it.toInt() and 0xFF; c in 0x20..0x7E || c == 0x0A || c == 0x09 }

    private fun notPgoutput(bytes: ByteArray): String {
        return if (isText(bytes)) "not a pgoutput message: the payload is text (\"${String(bytes, StandardCharsets.UTF_8).take(40)}\"), so the slot's output plugin is not pgoutput"
        else "not a pgoutput message type (0x%02x)".format(bytes[0].toInt() and 0xFF)
    }
}
