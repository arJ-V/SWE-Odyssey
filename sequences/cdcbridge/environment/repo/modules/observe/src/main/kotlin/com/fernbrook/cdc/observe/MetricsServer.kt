package com.fernbrook.cdc.observe

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import java.io.IOException
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.URI
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardCopyOption
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * Where the bridge serves its metrics. `CDC_METRICS_ADDR` (environment or `deploy/bridge.env`)
 * is `host:port`, or `off`. The default, `127.0.0.1:0`, takes a free port on the loopback
 * interface: several working trees and rehearsal bridges run on one host, and a fixed port would
 * make the second one fail to start. The address actually bound is written to
 * `.cdc/metrics.addr`, which `cdcctl metrics` reads to find a running bridge; a scraper that needs
 * a fixed port sets one.
 */
data class MetricsAddress(val host: String, val port: Int) {
    override fun toString(): String = if (host.contains(':')) "[$host]:$port" else "$host:$port"

    fun url(path: String = MetricsServer.METRICS_PATH): String = "http://$this$path"

    companion object {
        const val SETTING = "CDC_METRICS_ADDR"
        val DEFAULT = MetricsAddress("127.0.0.1", 0)

        /** The configured address, or null when the endpoint is turned off. */
        fun fromSetting(value: String?): MetricsAddress? {
            val v = value?.trim().orEmpty()
            if (v.isEmpty()) return DEFAULT
            if (v.equals("off", ignoreCase = true)) return null
            return parse(v)
        }

        fun parse(text: String): MetricsAddress {
            val t = text.trim()
            val (host, port) = when {
                t.startsWith("[") -> {
                    val end = t.indexOf(']')
                    require(end > 0 && t.length > end + 2 && t[end + 1] == ':') { "'$text' is not [host]:port" }
                    t.substring(1, end) to t.substring(end + 2)
                }
                t.count { it == ':' } == 1 -> t.substringBefore(':') to t.substringAfter(':')
                t.all { it.isDigit() } -> "127.0.0.1" to t
                else -> throw IllegalArgumentException("'$text' is not host:port")
            }
            val p = port.toIntOrNull()
            require(p != null && p in 0..65535) { "'$text': port must be 0..65535" }
            require(host.isNotBlank()) { "'$text': no host" }
            return MetricsAddress(host, p)
        }
    }
}

/**
 * The metrics endpoint: `GET /metrics` (the text format) and `GET /healthz` (`ok` while the
 * process serves). One thread serves requests, one at a time.
 *
 * A scrape runs the [collect] function at most once per [minIntervalMs]; requests in between get
 * the page the last collection made. Collection reads the warehouse through the admin socket's
 * handler and the source on a short connection of its own, so a scraper polling every few seconds
 * costs the applier no more than an operator running `cdcctl status`. A collection that throws
 * answers 500 with the first line of the error, and the next request tries again.
 */
class MetricsServer(
    private val address: MetricsAddress,
    private val collect: () -> String,
    private val minIntervalMs: Long = 5_000,
    private val clock: () -> Long = { System.nanoTime() / 1_000_000 },
) : AutoCloseable {
    private var server: HttpServer? = null
    private var cached: String? = null
    private var cachedAt: Long = Long.MIN_VALUE
    private var addressFile: Path? = null

    /** The address bound, after [start] (the real port when the setting asked for port 0). */
    val bound: MetricsAddress
        get() = server?.address?.let { MetricsAddress(address.host, it.port) } ?: throw IllegalStateException("not started")

    /** Binds and starts serving; with [addressFile], writes the bound address there (and removes it on [close]). */
    fun start(addressFile: Path? = null): MetricsAddress {
        val s = HttpServer.create(InetSocketAddress(address.host, address.port), 8)
        s.executor = Executors.newSingleThreadExecutor { r -> Thread(r, "cdc-metrics").apply { isDaemon = true } }
        s.createContext(METRICS_PATH) { ex -> handle(ex) { page() } }
        s.createContext(HEALTH_PATH) { ex -> handle(ex) { Response(200, "text/plain; charset=utf-8", "ok\n") } }
        s.createContext("/") { ex -> handle(ex) { Response(404, "text/plain; charset=utf-8", "not found: try $METRICS_PATH\n") } }
        s.start()
        server = s
        if (addressFile != null) {
            Files.createDirectories(addressFile.toAbsolutePath().parent)
            val tmp = addressFile.resolveSibling(addressFile.fileName.toString() + ".tmp")
            Files.writeString(tmp, bound.toString() + "\n")
            Files.move(tmp, addressFile, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
            this.addressFile = addressFile
        }
        return bound
    }

    private data class Response(val status: Int, val contentType: String, val body: String)

    @Synchronized
    private fun page(): Response {
        val now = clock()
        val fresh = cached != null && now - cachedAt < minIntervalMs
        if (!fresh) {
            val text = try {
                collect()
            } catch (e: Exception) {
                cached = null
                return Response(500, "text/plain; charset=utf-8", "collection failed: ${Part.firstLine(e)}\n")
            }
            cached = text
            cachedAt = now
        }
        return Response(200, ExpositionWriter.CONTENT_TYPE, cached!!)
    }

    private fun handle(exchange: HttpExchange, answer: () -> Response) {
        exchange.use { ex ->
            if (ex.requestMethod != "GET" && ex.requestMethod != "HEAD") {
                ex.responseHeaders.add("Allow", "GET, HEAD")
                ex.sendResponseHeaders(405, -1)
                return
            }
            val r = answer()
            val bytes = r.body.toByteArray(Charsets.UTF_8)
            ex.responseHeaders.add("Content-Type", r.contentType)
            ex.responseHeaders.add("Cache-Control", "no-store")
            if (ex.requestMethod == "HEAD") {
                ex.sendResponseHeaders(r.status, -1)
            } else {
                ex.sendResponseHeaders(r.status, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
        }
    }

    override fun close() {
        addressFile?.let { runCatching { Files.deleteIfExists(it) } }
        addressFile = null
        server?.let { s ->
            s.stop(0)
            (s.executor as? java.util.concurrent.ExecutorService)?.let { it.shutdown(); it.awaitTermination(2, TimeUnit.SECONDS) }
        }
        server = null
    }

    companion object {
        const val METRICS_PATH = "/metrics"
        const val HEALTH_PATH = "/healthz"
        const val ADDRESS_FILE = "metrics.addr"
    }
}

/** The client side: finding a running bridge's endpoint and reading it. */
object MetricsEndpoint {
    /** The address a running bridge wrote to `.cdc/metrics.addr`, or null. */
    fun discover(stateDir: Path): MetricsAddress? {
        val file = stateDir.resolve(MetricsServer.ADDRESS_FILE)
        if (!Files.isRegularFile(file)) return null
        return runCatching { MetricsAddress.parse(Files.readString(file).trim()) }.getOrNull()
    }

    /** Fetches [url] and returns its body; throws [IOException] on anything but 200. */
    fun fetch(url: String, timeoutMs: Int = 10_000): String {
        val c = URI(url).toURL().openConnection() as HttpURLConnection
        try {
            c.connectTimeout = timeoutMs
            c.readTimeout = timeoutMs
            c.requestMethod = "GET"
            val status = c.responseCode
            val stream = if (status in 200..299) c.inputStream else c.errorStream
            val body = stream?.use { it.readBytes().toString(Charsets.UTF_8) }.orEmpty()
            if (status != 200) throw IOException("$url answered $status: ${body.lineSequence().firstOrNull().orEmpty()}")
            return body
        } finally {
            c.disconnect()
        }
    }
}
