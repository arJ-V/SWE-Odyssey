package com.fernbrook.cdc.warehouse

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.StandardProtocolFamily
import java.net.UnixDomainSocketAddress
import java.nio.ByteBuffer
import java.nio.channels.SelectionKey
import java.nio.channels.Selector
import java.nio.channels.SocketChannel
import java.nio.file.Files
import java.nio.file.Path
import java.util.concurrent.TimeUnit

/** What is at the admin socket's path. */
enum class SocketState(val describes: String) {
    ABSENT("no socket: the bridge is not running"),
    STALE("a socket file nobody answers on: the bridge stopped without removing it"),
    LIVE("the bridge answers"),
}

/**
 * A client for the admin socket with deadlines, for the read-only tools. `AdminSocketClient`
 * (version 1) blocks until the bridge answers; a long scan of `hist` then holds a terminal for as
 * long as it runs. This client sends a version 2 request (the bridge's [AdminHandler] cancels
 * the statement at the request's deadline) and gives up on its own a little after that deadline,
 * which is what bounds the wait against a bridge that still runs the version 1 handler (that
 * bridge goes on running the statement; only this client stops waiting).
 *
 * The answer is read without blocking, through a selector, because a blocking read on a Unix
 * socket channel cannot be given a timeout.
 */
class AdminClient(private val path: Path, private val graceMs: Long = 2_000) {

    /**
     * Whether a bridge answers at [path]. A file with nobody listening is [SocketState.STALE]:
     * the bridge removes the file when it stops, so this is a bridge that was killed (`kill -9`,
     * the out-of-memory killer, a fault point). Connecting is enough to tell; nothing is sent.
     */
    fun state(): SocketState {
        if (!Files.exists(path)) return SocketState.ABSENT
        return try {
            SocketChannel.open(StandardProtocolFamily.UNIX).use { it.connect(UnixDomainSocketAddress.of(path)) }
            SocketState.LIVE
        } catch (e: IOException) {
            SocketState.STALE
        }
    }

    /** Sends [request] and parses the answer; throws [AdminTimeoutException] past the deadline. */
    fun send(request: AdminRequest): AdminAnswer {
        val line = request.encode()
        val deadlineMs = (request.timeoutMs ?: AdminLimits().defaultTimeoutMs) + graceMs
        val text = exchange(line, deadlineMs)
        return AdminAnswer.parse(text)
    }

    fun query(sql: String, timeoutMs: Long? = null, maxRows: Int? = null): ResultTable =
        send(AdminRequest(sql, timeoutMs, maxRows)).table

    private fun exchange(line: String, deadlineMs: Long): String {
        val deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(deadlineMs)
        val channel = try {
            SocketChannel.open(StandardProtocolFamily.UNIX).also { it.connect(UnixDomainSocketAddress.of(path)) }
        } catch (e: IOException) {
            throw IllegalStateException("cannot reach the bridge at $path (${e.message}); is it running? `cdcctl status`")
        }
        channel.use { ch ->
            val bytes = ByteBuffer.wrap((line + "\n").toByteArray(Charsets.UTF_8))
            while (bytes.hasRemaining()) ch.write(bytes)
            ch.configureBlocking(false)
            Selector.open().use { selector ->
                ch.register(selector, SelectionKey.OP_READ)
                val out = ByteArrayOutputStream()
                val buf = ByteBuffer.allocate(64 * 1024)
                while (true) {
                    val left = TimeUnit.NANOSECONDS.toMillis(deadline - System.nanoTime())
                    if (left <= 0) throw AdminTimeoutException(deadlineMs, out.size())
                    if (selector.select(left) == 0) continue
                    selector.selectedKeys().clear()
                    while (true) {
                        buf.clear()
                        val n = ch.read(buf)
                        if (n < 0) return out.toString(Charsets.UTF_8)
                        if (n == 0) break
                        out.write(buf.array(), 0, n)
                    }
                }
            }
        }
    }
}

/** The client stopped waiting; [received] bytes had arrived (an answer is sent whole, at the end). */
class AdminTimeoutException(val waitedMs: Long, val received: Int) :
    RuntimeException("no answer from the bridge within ${waitedMs} ms; the bridge may still be running the statement")
