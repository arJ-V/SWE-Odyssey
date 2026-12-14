package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.core.WalSizes
import java.nio.file.Path

/**
 * `cdcctl wh size`: where the warehouse file's space goes.
 *
 * - The file as DuckDB sees it (`PRAGMA database_size`): block size, blocks used and free, the
 *   write-ahead log. Free blocks are space a later checkpoint reuses; DuckDB 1.1 never shrinks the
 *   file, so a file much larger than its used blocks is one that once held more (a big resync's
 *   staging, a dropped rehearsal table) and is not a leak.
 * - The file on disk, and its `.wal` beside it. DuckDB checkpoints when the WAL passes its
 *   threshold and when the last connection closes, so a WAL that stays large belongs to a process
 *   that was killed rather than stopped (`cdcctl stop` closes the file).
 * - Per table, the blocks its column segments sit in (`pragma_storage_info`), the segments not
 *   yet checkpointed, and the compressions DuckDB chose. A block can hold segments of several
 *   columns, so a table's bytes are its distinct blocks times the block size: an upper bound,
 *   and the sum over tables can exceed the used blocks.
 *
 * Reads catalog functions only; never a row of a table.
 */
class StorageReport(private val reader: WarehouseReader, private val file: Path?) {

    data class Database(
        val blockSize: Long,
        val totalBlocks: Long,
        val usedBlocks: Long,
        val freeBlocks: Long,
        val walSize: String?,
        val memoryUsage: String?,
    )

    data class TableStorage(
        val qualifiedName: String,
        val estimatedRows: Long,
        val blocks: Long,
        val segments: Long,
        val pendingSegments: Long,
        val compressions: List<String>,
    ) {
        fun bytes(blockSize: Long): Long = blocks * blockSize
    }

    data class OnDisk(val databaseBytes: Long?, val walBytes: Long?)

    data class Report(val database: Database, val files: OnDisk, val tables: List<TableStorage>, val via: String) {
        val usedBytes: Long get() = database.usedBlocks * database.blockSize
        val totalBytes: Long get() = database.totalBlocks * database.blockSize

        fun bySchema(): Map<String, List<TableStorage>> = tables.groupBy { it.qualifiedName.substringBefore('.') }.toSortedMap()
    }

    fun report(schemas: Set<String> = emptySet()): Report {
        val db = reader.read("SELECT * FROM pragma_database_size() WHERE database_name = current_database()").maps().firstOrNull()
            ?: throw IllegalStateException("DuckDB reported no size for the current database")
        val database = Database(
            db["block_size"]?.toLongOrNull() ?: 0,
            db["total_blocks"]?.toLongOrNull() ?: 0,
            db["used_blocks"]?.toLongOrNull() ?: 0,
            db["free_blocks"]?.toLongOrNull() ?: 0,
            db["wal_size"], db["memory_usage"],
        )
        val tables = reader.read(TableInventory.LIST_SQL).rows
            .filter { it[2] == "table" && it[0] !in TableInventory.SYSTEM_SCHEMAS && (schemas.isEmpty() || it[0] in schemas) }
            .map { Triple(it[0]!!, it[1]!!, it[3]?.toLongOrNull() ?: 0L) }
        return Report(database, files(), storageOf(tables), reader.via)
    }

    private fun storageOf(tables: List<Triple<String, String, Long>>): List<TableStorage> {
        if (tables.isEmpty()) return emptyList()
        // One statement for every table: through the admin socket each statement is a round trip.
        val sql = tables.joinToString(" UNION ALL ") { (schema, name, _) ->
            val q = SqlText.literal("$schema.$name")
            "SELECT $q AS t, count(DISTINCT block_id) FILTER (WHERE persistent) AS blocks, count(*) AS segments, " +
                "count(*) FILTER (WHERE NOT persistent) AS pending, string_agg(DISTINCT compression, ',' ORDER BY compression) AS compressions " +
                "FROM pragma_storage_info($q)"
        }
        val rows = reader.read(sql).rows.associateBy { it[0]!! }
        return tables.map { (schema, name, estimate) ->
            val r = rows["$schema.$name"]
            TableStorage(
                "$schema.$name", estimate,
                r?.get(1)?.toLongOrNull() ?: 0, r?.get(2)?.toLongOrNull() ?: 0, r?.get(3)?.toLongOrNull() ?: 0,
                r?.get(4)?.split(',')?.filter { it.isNotBlank() } ?: emptyList(),
            )
        }
    }

    private fun files(): OnDisk {
        if (file == null) return OnDisk(null, null)
        val wal = file.resolveSibling(file.fileName.toString() + ".wal")
        return OnDisk(sizeOrNull(file), sizeOrNull(wal))
    }

    private fun sizeOrNull(p: Path): Long? = if (java.nio.file.Files.isRegularFile(p)) java.nio.file.Files.size(p) else null
}

object StorageReportText {
    fun render(r: StorageReport.Report, top: Int? = null): String {
        val db = r.database
        val sb = StringBuilder()
        r.files.databaseBytes?.let { sb.append("file          ${WalSizes.pretty(it)}\n") }
        r.files.walBytes?.let { sb.append("wal file      ${WalSizes.pretty(it)}\n") }
        sb.append("block size    ${WalSizes.pretty(db.blockSize)}\n")
        sb.append("blocks        ${ResultText.grouped(db.usedBlocks)} used, ${ResultText.grouped(db.freeBlocks)} free, ${ResultText.grouped(db.totalBlocks)} total")
        sb.append(" (${WalSizes.pretty(r.usedBytes)} of ${WalSizes.pretty(r.totalBytes)})\n")
        db.walSize?.let { sb.append("wal (DuckDB)  $it\n") }
        db.memoryUsage?.let { sb.append("memory        $it\n") }
        if (db.totalBlocks > 0 && db.freeBlocks * 2 > db.totalBlocks) {
            sb.append("more than half the file is free blocks: space a checkpoint reuses; DuckDB does not shrink the file\n")
        }
        sb.append('\n')
        val sorted = r.tables.sortedWith(compareByDescending<StorageReport.TableStorage> { it.blocks }.thenBy { it.qualifiedName })
        val shown = top?.let { sorted.take(it) } ?: sorted
        val table = ResultTable(
            listOf("table", "rows (est.)", "blocks", "size", "segments", "not checkpointed", "compression"),
            shown.map {
                listOf(
                    it.qualifiedName, it.estimatedRows.toString(), it.blocks.toString(), WalSizes.pretty(it.bytes(db.blockSize)),
                    it.segments.toString(), it.pendingSegments.toString(), it.compressions.joinToString(",").ifEmpty { null },
                )
            },
        )
        sb.append(ResultText().render(table))
        if (top != null && sorted.size > top) sb.append("(${sorted.size - top} smaller table(s) not shown)\n")
        sb.append('\n')
        for ((schema, tables) in r.bySchema()) {
            val blocks = tables.sumOf { it.blocks }
            sb.append("$schema: ${tables.size} table(s), ${ResultText.grouped(blocks)} block(s), at most ${WalSizes.pretty(blocks * db.blockSize)}\n")
        }
        val pending = r.tables.sumOf { it.pendingSegments }
        if (pending > 0) sb.append("$pending segment(s) are not checkpointed yet (in memory and the WAL until the next checkpoint)\n")
        sb.append("(${r.via})\n")
        return sb.toString()
    }
}
