package com.fernbrook.cdc.testkit

import com.fernbrook.cdc.warehouse.Migrations
import com.fernbrook.cdc.warehouse.Warehouse
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.nio.file.Files
import java.nio.file.Path

/** The repository root, from a module's test working directory. */
object TestRepo {
    fun root(): Path {
        var dir: Path? = Path.of("").toAbsolutePath()
        while (dir != null) {
            if (Files.isRegularFile(dir.resolve("tables.yaml"))) return dir
            dir = dir.parent
        }
        error("tests must run inside the repository")
    }
}

/** An in-memory warehouse with the baseline schema and this tree's migrations. */
object ScratchWarehouse {
    fun create(root: Path = TestRepo.root()): Warehouse {
        val wh = Warehouse.inMemory()
        wh.executeScript(Files.readString(root.resolve("warehouse/schema/baseline.sql")))
        Migrations(wh, root.resolve("warehouse/migrations")).applyPending { }
        return wh
    }
}

/** Builds pgoutput protocol 1 messages, for decoder and applier tests. */
class PgOutputBuilder {
    private val bytes = ByteArrayOutputStream()
    private val out = DataOutputStream(bytes)

    fun begin(finalLsn: Long, commitMicros: Long, xid: Int) = apply { out.writeByte('B'.code); out.writeLong(finalLsn); out.writeLong(commitMicros); out.writeInt(xid) }

    fun commit(commitLsn: Long, endLsn: Long, commitMicros: Long) = apply {
        out.writeByte('C'.code); out.writeByte(0); out.writeLong(commitLsn); out.writeLong(endLsn); out.writeLong(commitMicros)
    }

    fun relation(id: Int, namespace: String, name: String, identity: Char, columns: List<Triple<String, Int, Int>>, keys: Set<String>) = apply {
        out.writeByte('R'.code); out.writeInt(id); cstring(namespace); cstring(name); out.writeByte(identity.code)
        out.writeShort(columns.size)
        for ((col, oid, typmod) in columns) {
            out.writeByte(if (col in keys) 1 else 0); cstring(col); out.writeInt(oid); out.writeInt(typmod)
        }
    }

    /** Cells: a String is text, null is NULL, [UNCHANGED] is the unchanged-TOAST marker. */
    fun insert(id: Int, cells: List<Any?>) = apply { out.writeByte('I'.code); out.writeInt(id); out.writeByte('N'.code); tuple(cells) }

    fun update(id: Int, cells: List<Any?>, old: List<Any?>? = null, oldKind: Char = 'O') = apply {
        out.writeByte('U'.code); out.writeInt(id)
        if (old != null) { out.writeByte(oldKind.code); tuple(old) }
        out.writeByte('N'.code); tuple(cells)
    }

    fun delete(id: Int, old: List<Any?>, kind: Char = 'K') = apply { out.writeByte('D'.code); out.writeInt(id); out.writeByte(kind.code); tuple(old) }

    /** [options]: bit 1 CASCADE, bit 2 RESTART IDENTITY, as the source sets them. */
    fun truncate(options: Int, vararg ids: Int) = apply {
        out.writeByte('T'.code); out.writeInt(ids.size); out.writeByte(options); ids.forEach { out.writeInt(it) }
    }

    fun origin(lsn: Long, name: String) = apply { out.writeByte('O'.code); out.writeLong(lsn); cstring(name) }

    fun type(oid: Int, namespace: String, name: String) = apply { out.writeByte('Y'.code); out.writeInt(oid); cstring(namespace); cstring(name) }

    fun build(): ByteArray = bytes.toByteArray()

    private fun tuple(cells: List<Any?>) {
        out.writeShort(cells.size)
        for (c in cells) when (c) {
            null -> out.writeByte('n'.code)
            UNCHANGED -> out.writeByte('u'.code)
            else -> { val b = c.toString().toByteArray(); out.writeByte('t'.code); out.writeInt(b.size); out.write(b) }
        }
    }

    private fun cstring(s: String) { out.write(s.toByteArray()); out.writeByte(0) }

    companion object {
        val UNCHANGED = Any()
    }
}
