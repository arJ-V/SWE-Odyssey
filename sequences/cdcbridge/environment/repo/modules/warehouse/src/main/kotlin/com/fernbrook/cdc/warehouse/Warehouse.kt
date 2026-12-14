package com.fernbrook.cdc.warehouse

import java.nio.file.Files
import java.nio.file.Path
import java.sql.Connection
import java.sql.DriverManager
import java.sql.ResultSet
import java.util.Properties

/**
 * The warehouse: one DuckDB file with one writer (ADR 0010). While the bridge runs it owns the
 * file and serves reads over its admin socket; everything else opens the file only when the
 * bridge is stopped.
 */
class Warehouse private constructor(val path: Path, val connection: Connection, val readOnly: Boolean) : AutoCloseable {

    fun <T> transaction(block: (Connection) -> T): T {
        connection.autoCommit = false
        try {
            val result = block(connection)
            connection.commit()
            return result
        } catch (e: Throwable) {
            runCatching { connection.rollback() }
            throw e
        } finally {
            connection.autoCommit = true
        }
    }

    fun execute(sql: String, vararg params: Any?): Int = connection.prepareStatement(sql).use { st ->
        params.forEachIndexed { i, p -> st.setObject(i + 1, p) }
        st.executeUpdate()
    }

    fun executeScript(sql: String) {
        for (statement in SqlScript.split(sql)) {
            connection.createStatement().use { it.execute(statement) }
        }
    }

    fun <T> query(sql: String, vararg params: Any?, map: (ResultSet) -> T): List<T> =
        connection.prepareStatement(sql).use { st ->
            params.forEachIndexed { i, p -> st.setObject(i + 1, p) }
            st.executeQuery().use { rs ->
                val out = ArrayList<T>()
                while (rs.next()) out += map(rs)
                out
            }
        }

    fun rows(sql: String, vararg params: Any?): List<Map<String, Any?>> = query(sql, *params) { rs ->
        val md = rs.metaData
        (1..md.columnCount).associate { md.getColumnLabel(it) to rs.getObject(it) }
    }

    fun scalar(sql: String, vararg params: Any?): Any? = query(sql, *params) { it.getObject(1) }.firstOrNull()

    fun tableExists(schema: String, table: String): Boolean =
        (scalar("SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?", schema, table) as Number).toInt() > 0

    /** Column name to DuckDB type, in table order. */
    fun columns(schema: String, table: String): LinkedHashMap<String, String> {
        val out = LinkedHashMap<String, String>()
        query(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = ? AND table_name = ? ORDER BY ordinal_position",
            schema, table,
        ) { out[it.getString(1)] = it.getString(2) }
        return out
    }

    override fun close() {
        runCatching { connection.close() }
    }

    companion object {
        init {
            Class.forName("org.duckdb.DuckDBDriver")
        }

        fun open(path: Path, readOnly: Boolean = false): Warehouse {
            if (!readOnly) Files.createDirectories(path.toAbsolutePath().parent)
            else require(Files.exists(path)) { "no warehouse at $path" }
            val props = Properties()
            if (readOnly) props.setProperty("duckdb.read_only", "true")
            val connection = try {
                DriverManager.getConnection("jdbc:duckdb:${path.toAbsolutePath()}", props)
            } catch (e: java.sql.SQLException) {
                if (e.message?.contains("lock") == true) {
                    throw WarehouseBusyException("the warehouse at $path is in use (is the bridge running? `cdcctl stop`, or use `cdcctl wh query`)")
                }
                throw e
            }
            return Warehouse(path, connection, readOnly)
        }

        /** A warehouse in memory, for tests and for the marts' empty-schema build. */
        fun inMemory(): Warehouse = Warehouse(Path.of(":memory:"), DriverManager.getConnection("jdbc:duckdb:"), false)
    }
}

class WarehouseBusyException(message: String) : RuntimeException(message)

/** Splits a SQL script on semicolons outside quotes and comments. */
object SqlScript {
    fun split(sql: String): List<String> {
        val out = ArrayList<String>()
        val cur = StringBuilder()
        var i = 0
        var quote: Char? = null
        while (i < sql.length) {
            val c = sql[i]
            when {
                quote != null -> { cur.append(c); if (c == quote) quote = null }
                c == '\'' || c == '"' -> { quote = c; cur.append(c) }
                c == '-' && i + 1 < sql.length && sql[i + 1] == '-' -> {
                    while (i < sql.length && sql[i] != '\n') i++
                    cur.append('\n')
                }
                c == ';' -> { if (cur.isNotBlank()) out += cur.toString().trim(); cur.clear() }
                else -> cur.append(c)
            }
            i++
        }
        if (cur.isNotBlank()) out += cur.toString().trim()
        return out
    }
}
