package com.fernbrook.cdc.warehouse

import org.duckdb.DuckDBConnection
import java.sql.Connection

/**
 * The admin socket's protocol, version 2. Version 1 (`AdminSocketServer` with `Tsv.of`, and
 * `AdminSocketClient`) is one SQL line in, `OK` plus tab-separated text out; it has no deadline,
 * prints NULL as the word `NULL`, and breaks a value that holds a tab or a newline across cells.
 *
 * Version 2 keeps the same socket and the same one-line framing, and is chosen per request:
 *
 * ```
 * request   /*cdc-admin v2 timeout_ms=30000 max_rows=1000*/ SELECT ...
 * answer    OK v2
 *           <column>\t<column>...            names, escaped
 *           <value>\t<value>...              one line per row, escaped; NULL is \N
 *           #end rows=<n> truncated=<0|1> elapsed_ms=<ms>
 * failure   ERROR v2 <code>
 *           <message>
 * ```
 *
 * Escaping is the COPY text format's: backslash, tab, newline and carriage return as `\\`, `\t`,
 * `\n`, `\r`. The options ride in a block comment, so a version 1 handler, which hands the line to
 * DuckDB as it is, still runs the statement and answers in version 1; [AdminAnswer.parse] reads
 * both. A version 1 request (no comment) gets a version 1 answer from [AdminHandler], so the old
 * client keeps working against a bridge that runs the new handler.
 */
data class AdminRequest(val sql: String, val timeoutMs: Long? = null, val maxRows: Int? = null, val version: Int = 2) {
    init {
        require(timeoutMs == null || timeoutMs > 0) { "timeout must be positive" }
        require(maxRows == null || maxRows > 0) { "max rows must be positive" }
    }

    /** The request line, without its newline. */
    fun encode(): String {
        val body = SqlText.oneLine(sql)
        if (version == 1) return body
        val opts = buildList {
            add("v2")
            timeoutMs?.let { add("timeout_ms=$it") }
            maxRows?.let { add("max_rows=$it") }
        }
        return "$HEADER_OPEN${opts.joinToString(" ")}*/ $body"
    }

    companion object {
        const val HEADER_OPEN = "/*cdc-admin "
        private val OPTION = Regex("([a-z_]+)=([0-9]+)")

        fun decode(line: String): AdminRequest {
            val text = line.trimStart()
            if (!text.startsWith(HEADER_OPEN)) return AdminRequest(text, version = 1)
            val end = text.indexOf("*/")
            require(end > 0) { "unterminated request header" }
            val words = text.substring(HEADER_OPEN.length, end).trim().split(Regex("\\s+"))
            require(words.firstOrNull() == "v2") { "unknown protocol version in '${text.substring(0, end + 2)}'" }
            var timeout: Long? = null
            var rows: Int? = null
            for (w in words.drop(1)) {
                val m = OPTION.matchEntire(w) ?: throw IllegalArgumentException("bad request option '$w'")
                when (m.groupValues[1]) {
                    "timeout_ms" -> timeout = m.groupValues[2].toLong()
                    "max_rows" -> rows = m.groupValues[2].toInt()
                    else -> throw IllegalArgumentException("unknown request option '${m.groupValues[1]}'")
                }
            }
            return AdminRequest(text.substring(end + 2).trim(), timeout, rows, version = 2)
        }
    }
}

/** Why a version 2 request failed: the code on the `ERROR v2` line. */
enum class AdminErrorCode { TIMEOUT, SQL, REQUEST }

class AdminRequestException(val code: AdminErrorCode, message: String) : RuntimeException(message)

/** COPY-text escaping for version 2 cells. */
object AdminEscape {
    const val NULL = "\\N"

    fun cell(value: String?): String {
        if (value == null) return NULL
        if (value.none { it == '\\' || it == '\t' || it == '\n' || it == '\r' }) return value
        val sb = StringBuilder(value.length + 8)
        for (c in value) when (c) {
            '\\' -> sb.append("\\\\")
            '\t' -> sb.append("\\t")
            '\n' -> sb.append("\\n")
            '\r' -> sb.append("\\r")
            else -> sb.append(c)
        }
        return sb.toString()
    }

    fun uncell(text: String): String? {
        if (text == NULL) return null
        if ('\\' !in text) return text
        val sb = StringBuilder(text.length)
        var i = 0
        while (i < text.length) {
            val c = text[i]
            if (c == '\\' && i + 1 < text.length) {
                when (val n = text[i + 1]) {
                    't' -> sb.append('\t')
                    'n' -> sb.append('\n')
                    'r' -> sb.append('\r')
                    '\\' -> sb.append('\\')
                    else -> { sb.append(c); sb.append(n) }
                }
                i += 2
            } else {
                sb.append(c); i++
            }
        }
        return sb.toString()
    }
}

/** A parsed answer, of either version. */
data class AdminAnswer(val version: Int, val table: ResultTable, val elapsedMs: Long?) {
    companion object {
        private val TRAILER = Regex("#end rows=(\\d+) truncated=([01]) elapsed_ms=(\\d+)")

        fun parse(text: String): AdminAnswer {
            val firstBreak = text.indexOf('\n').let { if (it < 0) text.length else it }
            val status = text.substring(0, firstBreak)
            val body = if (firstBreak < text.length) text.substring(firstBreak + 1) else ""
            return when {
                // [AdminSocketServer] writes "OK" before whatever its handler returns, so a
                // version 2 answer from [AdminHandler] arrives behind one more status line.
                status == "OK" && (body.startsWith("OK v2\n") || body.startsWith("ERROR v2")) -> parse(body)
                status == "OK" -> AdminAnswer(1, parseV1(body), null)
                status == "OK v2" -> parseV2(body)
                status == "ERROR" -> throw IllegalStateException(body.trimEnd())
                status.startsWith("ERROR v2") -> {
                    val code = runCatching { AdminErrorCode.valueOf(status.removePrefix("ERROR v2").trim().uppercase()) }
                        .getOrDefault(AdminErrorCode.SQL)
                    throw AdminRequestException(code, body.trimEnd())
                }
                else -> throw IllegalStateException("not an admin socket answer: '${status.take(60)}'")
            }
        }

        /**
         * Version 1 as `Tsv.of` writes it: a value that held a newline has split its row, and the
         * word NULL cannot be told from a NULL. A line that cannot be a row of its own (fewer
         * cells than the header), or that follows a row still short of cells, continues the last
         * value of the row before it; this puts back values with newlines in the last column (a
         * plan's JSON) and in any column of a row that came out short.
         */
        private fun parseV1(body: String): ResultTable {
            val lines = body.trimEnd('\n').split('\n')
            if (lines.isEmpty() || lines[0].isEmpty()) return ResultTable(emptyList(), emptyList())
            val header = lines[0].split('\t')
            val rows = ArrayList<MutableList<String>>()
            for (line in lines.drop(1)) {
                val cells = line.split('\t')
                val last = rows.lastOrNull()
                if (last != null && (last.size < header.size || cells.size < header.size)) {
                    last[last.lastIndex] = last.last() + "\n" + cells.first()
                    last.addAll(cells.drop(1))
                } else {
                    rows += cells.toMutableList()
                }
            }
            return ResultTable(header, rows.map { r -> r.map { if (it == "NULL") null else it } })
        }

        private fun parseV2(body: String): AdminAnswer {
            val lines = body.split('\n').dropLastWhile { it.isEmpty() }
            val trailer = lines.lastOrNull()?.let { TRAILER.matchEntire(it) }
                ?: throw IllegalStateException("answer ended before its trailer (the bridge stopped while answering?)")
            val content = lines.dropLast(1)
            val header = content.firstOrNull()?.split('\t')?.map { AdminEscape.uncell(it) ?: "" } ?: emptyList()
            val rows = content.drop(1).map { line -> line.split('\t').map { AdminEscape.uncell(it) } }
            val declared = trailer.groupValues[1].toInt()
            check(declared == rows.size) { "answer declares $declared row(s) but carries ${rows.size}" }
            return AdminAnswer(2, ResultTable(header, rows, trailer.groupValues[2] == "1"), trailer.groupValues[3].toLong())
        }
    }
}

/** Bounds the handler puts on version 2 requests. Version 1 requests run as they always did. */
data class AdminLimits(
    val defaultTimeoutMs: Long = 30_000,
    val maxTimeoutMs: Long = 600_000,
    val defaultMaxRows: Int = 100_000,
    val maxRows: Int = 1_000_000,
) {
    fun timeout(requested: Long?): Long = (requested ?: defaultTimeoutMs).coerceAtMost(maxTimeoutMs)
    fun rows(requested: Int?): Int = (requested ?: defaultMaxRows).coerceAtMost(maxRows)
}

/**
 * The bridge side of both versions: a drop-in for the `Tsv.of` handler the bridge gives
 * [AdminSocketServer], which frames its answers unchanged. Each request runs on a duplicate of the warehouse's connection (the same
 * database, its own transaction), so a cancelled read interrupts only itself and never the
 * applier's statements, and a read sees committed batches only.
 *
 * Requests are answered one at a time, as the socket accepts them.
 */
class AdminHandler(
    private val warehouse: Warehouse,
    private val limits: AdminLimits = AdminLimits(),
    private val query: TimedQuery = TimedQuery(),
) : (String) -> String, AutoCloseable {
    private var reader: Connection? = null

    @Synchronized
    override fun invoke(line: String): String {
        val request = try {
            AdminRequest.decode(line)
        } catch (e: IllegalArgumentException) {
            return "ERROR v2 request\n${e.message}"
        }
        return if (request.version == 1) answerV1(request) else answerV2(request)
    }

    /** Version 1: what `Tsv.of` answered, with errors raised for the socket server to frame. */
    private fun answerV1(request: AdminRequest): String {
        val out = query.run(connection(), request.sql, timeoutMs = null, maxRows = null)
        val sb = StringBuilder()
        sb.append(out.table.columns.joinToString("\t")).append('\n')
        for (row in out.table.rows) sb.append(row.joinToString("\t") { it ?: "NULL" }).append('\n')
        return sb.toString()
    }

    private fun answerV2(request: AdminRequest): String {
        val rows = limits.rows(request.maxRows)
        val out = try {
            query.run(connection(), request.sql, limits.timeout(request.timeoutMs), rows)
        } catch (e: QueryTimeoutException) {
            reset()
            return "ERROR v2 timeout\n${e.message}"
        } catch (e: java.sql.SQLException) {
            return "ERROR v2 sql\n${e.message}"
        }
        val sb = StringBuilder("OK v2\n")
        sb.append(out.table.columns.joinToString("\t") { AdminEscape.cell(it) }).append('\n')
        for (row in out.table.rows) sb.append(row.joinToString("\t") { AdminEscape.cell(it) }).append('\n')
        sb.append("#end rows=${out.table.rows.size} truncated=${if (out.table.truncated) 1 else 0} elapsed_ms=${out.elapsedMs}\n")
        return sb.toString()
    }

    private fun connection(): Connection =
        reader?.takeIf { !it.isClosed } ?: warehouse.connection.unwrap(DuckDBConnection::class.java).duplicate().also { reader = it }

    /** After an interrupt the duplicate is dropped; the next request gets a fresh one. */
    private fun reset() {
        runCatching { reader?.close() }
        reader = null
    }

    @Synchronized
    override fun close() = reset()
}
