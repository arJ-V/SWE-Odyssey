package com.fernbrook.cdc.warehouse

import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.StandardProtocolFamily
import java.net.UnixDomainSocketAddress
import java.nio.channels.Channels
import java.nio.channels.ServerSocketChannel
import java.nio.channels.SocketChannel
import java.nio.file.Files
import java.nio.file.Path
import kotlin.concurrent.thread

/**
 * The bridge's admin socket: while the bridge owns the warehouse, `cdcctl wh query` sends one SQL
 * statement per connection and gets tab-separated rows back (first line: column names). Reads
 * only: the socket runs each statement in a read-only transaction.
 */
class AdminSocketServer(private val path: Path, private val handler: (String) -> String) : AutoCloseable {
    private var server: ServerSocketChannel? = null

    fun start() {
        Files.deleteIfExists(path)
        val ch = ServerSocketChannel.open(StandardProtocolFamily.UNIX)
        ch.bind(UnixDomainSocketAddress.of(path))
        server = ch
        thread(isDaemon = true, name = "admin-socket") {
            while (ch.isOpen) {
                val client = runCatching { ch.accept() }.getOrNull() ?: break
                client.use { c ->
                    val reader = BufferedReader(InputStreamReader(Channels.newInputStream(c), Charsets.UTF_8))
                    val sql = reader.readLine() ?: return@use
                    val answer = runCatching { "OK\n" + handler(sql) }.getOrElse { "ERROR\n" + (it.message ?: it.toString()) }
                    OutputStreamWriter(Channels.newOutputStream(c), Charsets.UTF_8).apply { write(answer); flush() }
                }
            }
        }
    }

    override fun close() {
        runCatching { server?.close() }
        runCatching { Files.deleteIfExists(path) }
    }
}

object AdminSocketClient {
    fun available(path: Path): Boolean = Files.exists(path)

    /** Returns the answer's lines; throws with the bridge's error message. */
    fun query(path: Path, sql: String): String {
        SocketChannel.open(UnixDomainSocketAddress.of(path)).use { c ->
            val out = OutputStreamWriter(Channels.newOutputStream(c), Charsets.UTF_8)
            out.write(sql.replace('\n', ' ') + "\n"); out.flush()
            val text = BufferedReader(InputStreamReader(Channels.newInputStream(c), Charsets.UTF_8)).readText()
            if (text.startsWith("ERROR\n")) throw IllegalStateException(text.removePrefix("ERROR\n"))
            return text.removePrefix("OK\n")
        }
    }
}

/** Formats a result for the socket and for `cdcctl wh query`: tab-separated, header first. */
object Tsv {
    fun of(warehouse: Warehouse, sql: String): String {
        val sb = StringBuilder()
        warehouse.connection.createStatement().use { st ->
            st.executeQuery(sql).use { rs ->
                val md = rs.metaData
                sb.append((1..md.columnCount).joinToString("\t") { md.getColumnLabel(it) }).append('\n')
                while (rs.next()) {
                    sb.append((1..md.columnCount).joinToString("\t") { rs.getString(it) ?: "NULL" }).append('\n')
                }
            }
        }
        return sb.toString()
    }
}
