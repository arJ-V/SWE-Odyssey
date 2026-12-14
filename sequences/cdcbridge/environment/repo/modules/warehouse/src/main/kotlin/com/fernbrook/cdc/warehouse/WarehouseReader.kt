package com.fernbrook.cdc.warehouse

import java.nio.file.Path

/**
 * Rows read from the warehouse as text, the way `cdcctl wh query` prints them. [truncated] is
 * true when a row cap stopped the read before the last row.
 */
data class ResultTable(val columns: List<String>, val rows: List<List<String?>>, val truncated: Boolean = false) {
    val isEmpty: Boolean get() = rows.isEmpty()

    fun index(column: String): Int = columns.indexOf(column).also {
        require(it >= 0) { "no column '$column' in the result (${columns.joinToString(", ")})" }
    }

    fun values(column: String): List<String?> = index(column).let { i -> rows.map { it[i] } }

    fun maps(): List<Map<String, String?>> = rows.map { r -> columns.indices.associate { columns[it] to r[it] } }

    /** The single value of a one-row, one-column result (null for no row). */
    fun single(): String? = rows.firstOrNull()?.firstOrNull()
}

/**
 * Read access to the warehouse for tools that never write: through the bridge's admin socket
 * while it runs (ADR 0010), else the file opened read-only. The tools in this module (`wh tables`,
 * `wh columns`, `wh size`, `wh explain`, `ops diff`, the meta browser) take a reader, so each works
 * the same whether or not the bridge is up, and none of them can change a row.
 */
interface WarehouseReader : AutoCloseable {
    /** Where the rows come from, for a tool's footer ("via the bridge", "from .cdc/warehouse.duckdb"). */
    val via: String

    fun read(sql: String, maxRows: Int? = null): ResultTable

    fun scalar(sql: String): String? = read(sql, maxRows = 1).single()

    override fun close() = Unit
}

/** The warehouse file, open read-only (the bridge is stopped). */
class FileReader(
    private val warehouse: Warehouse,
    private val timeoutMs: Long? = null,
    private val closeWarehouse: Boolean = false,
    private val query: TimedQuery = TimedQuery(),
) : WarehouseReader {
    override val via: String = "from ${warehouse.path}"

    override fun read(sql: String, maxRows: Int?): ResultTable = query.run(warehouse.connection, sql, timeoutMs, maxRows).table

    override fun close() {
        if (closeWarehouse) warehouse.close()
    }
}

/** The bridge's admin socket (the bridge runs and owns the file). */
class SocketReader(private val client: AdminClient, private val timeoutMs: Long? = null) : WarehouseReader {
    override val via: String = "via the bridge's admin socket"

    override fun read(sql: String, maxRows: Int?): ResultTable = client.query(sql, timeoutMs, maxRows)
}

object WarehouseReaders {
    /**
     * The reader a read-only tool should use for the warehouse at [warehouse]: the socket at
     * [socket] when a bridge answers there, else the file, read-only. A stale socket (a bridge that
     * was killed) is passed over; opening the file then fails with the usual "in use" message if a
     * process does still hold it.
     */
    fun open(warehouse: Path, socket: Path, timeoutMs: Long? = 60_000): WarehouseReader =
        when (AdminClient(socket).state()) {
            SocketState.LIVE -> SocketReader(AdminClient(socket), timeoutMs)
            SocketState.ABSENT, SocketState.STALE -> FileReader(Warehouse.open(warehouse, readOnly = true), timeoutMs, closeWarehouse = true)
        }
}
