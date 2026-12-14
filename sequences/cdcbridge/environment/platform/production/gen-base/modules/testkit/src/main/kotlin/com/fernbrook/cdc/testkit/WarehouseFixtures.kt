package com.fernbrook.cdc.testkit

import com.fernbrook.cdc.policy.MaskSettings
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.warehouse.Migrations
import com.fernbrook.cdc.warehouse.Warehouse
import java.nio.file.Files
import java.nio.file.Path
import java.util.Comparator

/**
 * Mask keys for tests. They are made up here and are not any environment's keys; a test that
 * needs a hash computes it with [masker], never by hand.
 */
object TestMasks {
    val KEYS: Map<Int, ByteArray> = mapOf(
        1 to "testkit-mask-key-one".toByteArray(),
        2 to "testkit-mask-key-two".toByteArray(),
    )

    /** The masker a test bridge writes with: version 1 keys, the default normalizers unless given. */
    fun masker(settings: MaskSettings = MaskSettings.DEFAULT, keys: Map<Int, ByteArray> = KEYS): Masker = Masker(keys, settings)
}

/**
 * A warehouse file in a directory of its own: the baseline schema and this tree's migrations, as
 * `cdcctl wh init` makes one. For tests that open a warehouse by path (read-only opens, restores,
 * a second process's view); [close] deletes the directory.
 */
class ScratchWarehouseDir private constructor(val dir: Path) : AutoCloseable {
    val path: Path = dir.resolve("warehouse.duckdb")

    /** Opens the file; the caller closes it before the next [open] for writing (one writer, ADR 0010). */
    fun open(readOnly: Boolean = false): Warehouse = Warehouse.open(path, readOnly)

    override fun close() {
        if (!Files.exists(dir)) return
        Files.walk(dir).use { s -> s.sorted(Comparator.reverseOrder()).forEach { Files.deleteIfExists(it) } }
    }

    companion object {
        fun create(root: Path = TestRepo.root()): ScratchWarehouseDir {
            val d = ScratchWarehouseDir(Files.createTempDirectory("cdc-scratch-wh-"))
            d.open().use { wh ->
                wh.executeScript(Files.readString(root.resolve("warehouse/schema/baseline.sql")))
                Migrations(wh, root.resolve("warehouse/migrations")).applyPending { }
            }
            return d
        }
    }
}

/**
 * Warehouse contents as text, for comparing two warehouses or a warehouse with what a test
 * expects. Every value is its `getString` text (`"120.00"`, `"2025-03-04"`, `"true"`, null), so
 * two warehouses compare equal exactly when their values print the same.
 */
object WarehouseDump {
    fun rows(wh: Warehouse, sql: String, vararg params: Any?): List<List<String?>> =
        wh.query(sql, *params) { rs -> (1..rs.metaData.columnCount).map { rs.getString(it) } }

    /**
     * `raw.<table>`'s [columns] (default: every column without a leading underscore, which are the
     * bridge's bookkeeping), ordered by [orderBy] (default: the first column).
     */
    fun raw(wh: Warehouse, table: String, columns: List<String>? = null, orderBy: String? = null): List<List<String?>> {
        val cols = columns ?: wh.columns("raw", table).keys.filter { !it.startsWith("_") }
        require(cols.isNotEmpty()) { "raw.$table has no columns to dump" }
        val order = orderBy ?: "\"${cols.first()}\""
        return rows(wh, "SELECT ${cols.joinToString(", ") { "\"$it\"" }} FROM raw.$table ORDER BY $order")
    }

    fun count(wh: Warehouse, relation: String, where: String? = null): Long =
        (wh.scalar("SELECT count(*) FROM $relation" + (where?.let { " WHERE $it" } ?: "")) as Number).toLong()

    /**
     * Null when [a] and [b] are equal; otherwise what differs, for an assertion message: the row
     * counts, then up to [limit] rows each side has that the other does not.
     */
    fun difference(a: List<List<String?>>, b: List<List<String?>>, limit: Int = 5): String? {
        if (a == b) return null
        val setA = a.toHashSet()
        val setB = b.toHashSet()
        val onlyA = a.filter { it !in setB }
        val onlyB = b.filter { it !in setA }
        return buildString {
            append("${a.size} row(s) against ${b.size}")
            if (onlyA.isEmpty() && onlyB.isEmpty()) append("; the same rows in another order or multiplicity")
            if (onlyA.isNotEmpty()) append("\n  only left (${onlyA.size}): ").append(onlyA.take(limit).joinToString("; "))
            if (onlyB.isNotEmpty()) append("\n  only right (${onlyB.size}): ").append(onlyB.take(limit).joinToString("; "))
        }
    }
}
