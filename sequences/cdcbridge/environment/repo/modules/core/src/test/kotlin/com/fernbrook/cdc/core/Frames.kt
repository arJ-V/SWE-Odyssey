package com.fernbrook.cdc.core

import java.io.ByteArrayOutputStream
import java.io.DataOutputStream

/**
 * pgoutput messages for this module's tests, one message per call (testkit's `PgOutputBuilder`
 * builds the same bytes for the modules that depend on testkit; core does not).
 */
object Frames {
    private fun message(body: DataOutputStream.() -> Unit): ByteArray {
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).body()
        return bytes.toByteArray()
    }

    private fun DataOutputStream.cstring(s: String) { write(s.toByteArray()); writeByte(0) }

    private fun DataOutputStream.tuple(cells: List<String?>) {
        writeShort(cells.size)
        for (c in cells) {
            if (c == null) writeByte('n'.code) else {
                val b = c.toByteArray(); writeByte('t'.code); writeInt(b.size); write(b)
            }
        }
    }

    fun begin(finalLsn: Long, micros: Long, xid: Int) = message { writeByte('B'.code); writeLong(finalLsn); writeLong(micros); writeInt(xid) }

    fun commit(commitLsn: Long, endLsn: Long, micros: Long) = message {
        writeByte('C'.code); writeByte(0); writeLong(commitLsn); writeLong(endLsn); writeLong(micros)
    }

    fun origin(lsn: Long, name: String) = message { writeByte('O'.code); writeLong(lsn); cstring(name) }

    fun type(oid: Int, namespace: String, name: String) = message { writeByte('Y'.code); writeInt(oid); cstring(namespace); cstring(name) }

    /** Columns as (name, type oid, typmod); [keys] are flagged as identity columns. */
    fun relation(id: Int, namespace: String, name: String, columns: List<Triple<String, Int, Int>>, keys: Set<String>, identity: Char = 'd') = message {
        writeByte('R'.code); writeInt(id); cstring(namespace); cstring(name); writeByte(identity.code); writeShort(columns.size)
        for ((col, oid, typmod) in columns) { writeByte(if (col in keys) 1 else 0); cstring(col); writeInt(oid); writeInt(typmod) }
    }

    fun insert(id: Int, cells: List<String?>) = message { writeByte('I'.code); writeInt(id); writeByte('N'.code); tuple(cells) }

    fun update(id: Int, cells: List<String?>, old: List<String?>? = null, oldKind: Char = 'K') = message {
        writeByte('U'.code); writeInt(id)
        if (old != null) { writeByte(oldKind.code); tuple(old) }
        writeByte('N'.code); tuple(cells)
    }

    fun delete(id: Int, old: List<String?>, kind: Char = 'K') = message { writeByte('D'.code); writeInt(id); writeByte(kind.code); tuple(old) }

    fun truncate(options: Int, vararg ids: Int) = message { writeByte('T'.code); writeInt(ids.size); writeByte(options); ids.forEach { writeInt(it) } }

    fun numeric(p: Int, s: Int): Int = ((p shl 16) or s) + 4
}
