package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.core.HouseClock
import java.nio.file.Files
import java.nio.file.Path
import java.sql.Timestamp
import kotlin.io.path.name

data class MigrationFile(val number: Int, val name: String, val path: Path)

class LedgerException(message: String) : RuntimeException(message)

/**
 * Warehouse migrations (ADR 0008): schema only, numbered, applied once in order and recorded in
 * `meta.schema_migrations`. Numbers applied everywhere are pruned from the tree, so deploy refuses
 * a number at or below the highest applied one unless it is already recorded under that name.
 */
class Migrations(private val warehouse: Warehouse, private val dir: Path) {
    companion object {
        private val FILE = Regex("(\\d{4})_([a-z0-9_]+)\\.sql")

        fun files(dir: Path): List<MigrationFile> {
            if (!Files.isDirectory(dir)) return emptyList()
            return Files.list(dir).use { it.toList() }.mapNotNull { p ->
                FILE.matchEntire(p.name)?.let { MigrationFile(it.groupValues[1].toInt(), it.groupValues[2], p) }
            }.sortedBy { it.number }
        }
    }

    fun applied(): Map<Int, String> =
        warehouse.query("SELECT number, name FROM meta.schema_migrations ORDER BY number") { it.getInt(1) to it.getString(2) }.toMap()

    fun pending(): List<MigrationFile> {
        val applied = applied()
        val highest = applied.keys.maxOrNull() ?: 0
        return files(dir).filter { f ->
            val done = applied[f.number]
            when {
                done == f.name -> false
                done != null -> throw LedgerException("warehouse/migrations/${f.path.name}: number ${f.number} was applied as '$done'")
                f.number <= highest -> throw LedgerException(
                    "warehouse/migrations/${f.path.name}: number ${f.number} is at or below the highest applied ($highest); use ${highest + 1} or above"
                )
                else -> true
            }
        }
    }

    fun applyPending(log: (String) -> Unit): Int {
        val todo = pending()
        for (f in todo) {
            warehouse.transaction {
                warehouse.executeScript(Files.readString(f.path))
                warehouse.execute(
                    "INSERT INTO meta.schema_migrations (number, name, applied_at) VALUES (?, ?, ?)",
                    f.number, f.name, Timestamp.from(HouseClock.now()),
                )
            }
            log("warehouse: applied migration ${f.path.name}")
        }
        return todo.size
    }
}
