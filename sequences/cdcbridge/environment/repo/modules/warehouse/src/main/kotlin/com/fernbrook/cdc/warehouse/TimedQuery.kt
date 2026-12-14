package com.fernbrook.cdc.warehouse

import java.sql.Connection
import java.sql.SQLException
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * One read with a deadline and a row cap, for the admin socket and the read-only tools.
 *
 * DuckDB's JDBC driver ignores `setQueryTimeout` (1.1.3 logs "not supported" and carries on), so
 * the deadline is ours: a timer calls `Statement.cancel()`, which interrupts the statement's
 * connection, and the interrupted query fails with an "Interrupted" error that [run] turns into
 * [QueryTimeoutException]. Interrupting works on the connection, so a timed query must run on a
 * connection nothing else is using at the time: the admin handler gives each request a duplicate
 * of the bridge's connection, never the one the applier writes through.
 *
 * Values are read with `getString`, as `cdcctl wh query` always printed them (DECIMAL keeps its
 * scale, TIMESTAMPTZ prints in the session's zone, NULL is null).
 */
class TimedQuery(private val scheduler: ScheduledExecutorService = SHARED) {

    data class Outcome(val table: ResultTable, val elapsedMs: Long)

    fun run(connection: Connection, sql: String, timeoutMs: Long?, maxRows: Int?): Outcome {
        val started = System.nanoTime()
        val fired = AtomicBoolean(false)
        connection.createStatement().use { st ->
            val timer = timeoutMs?.let { ms ->
                scheduler.schedule({
                    fired.set(true)
                    runCatching { st.cancel() }
                }, ms, TimeUnit.MILLISECONDS)
            }
            try {
                val hasResult = st.execute(sql)
                if (!hasResult) {
                    return Outcome(ResultTable(listOf("Count"), listOf(listOf(st.updateCount.toString()))), elapsed(started))
                }
                st.resultSet.use { rs ->
                    val md = rs.metaData
                    val columns = (1..md.columnCount).map { md.getColumnLabel(it) }
                    val rows = ArrayList<List<String?>>()
                    var truncated = false
                    while (rs.next()) {
                        if (maxRows != null && rows.size >= maxRows) { truncated = true; break }
                        rows += (1..md.columnCount).map { rs.getString(it) }
                        if (fired.get()) throw QueryTimeoutException(timeoutMs ?: 0, elapsed(started))
                    }
                    return Outcome(ResultTable(columns, rows, truncated), elapsed(started))
                }
            } catch (e: SQLException) {
                if (fired.get() || e.message?.contains("Interrupted", ignoreCase = true) == true) {
                    throw QueryTimeoutException(timeoutMs ?: 0, elapsed(started))
                }
                throw e
            } finally {
                timer?.cancel(false)
            }
        }
    }

    private fun elapsed(started: Long): Long = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started)

    companion object {
        /** One daemon timer thread for every timed query in the process. */
        val SHARED: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor { r ->
            Thread(r, "warehouse-query-timer").apply { isDaemon = true }
        }
    }
}

/** A read cancelled at its deadline. The statement was interrupted; nothing it read is returned. */
class QueryTimeoutException(val timeoutMs: Long, val elapsedMs: Long) :
    RuntimeException("query cancelled after ${elapsedMs} ms (limit ${timeoutMs} ms); narrow it, or raise --timeout")
