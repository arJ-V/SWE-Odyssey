package com.fernbrook.cdc.observe

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.nio.file.Files
import java.nio.file.Path

class MetricsServerTest {
    private fun request(url: String, method: String = "GET"): Triple<Int, String?, String> {
        val c = URI(url).toURL().openConnection() as HttpURLConnection
        c.requestMethod = method
        val status = c.responseCode
        val body = (if (status < 400) c.inputStream else c.errorStream)?.use { it.readBytes().toString(Charsets.UTF_8) }.orEmpty()
        return Triple(status, c.getHeaderField("Content-Type"), body)
    }

    @Test
    fun `serves the page, writes its address, and removes it on close`(@TempDir dir: Path) {
        val file = dir.resolve(MetricsServer.ADDRESS_FILE)
        MetricsServer(MetricsAddress.DEFAULT, { "# TYPE cdc_bridge_up gauge\ncdc_bridge_up 1\n" }).use { server ->
            val bound = server.start(file)
            bound.port shouldBe server.bound.port
            (bound.port > 0) shouldBe true
            Files.readString(file).trim() shouldBe bound.toString()
            MetricsEndpoint.discover(dir) shouldBe bound
            val (status, type, body) = request(bound.url())
            status shouldBe 200
            type shouldBe ExpositionWriter.CONTENT_TYPE
            body shouldBe "# TYPE cdc_bridge_up gauge\ncdc_bridge_up 1\n"
            MetricsEndpoint.fetch(bound.url()) shouldBe body
            request(bound.url(MetricsServer.HEALTH_PATH)).third shouldBe "ok\n"
            request(bound.url("/other")).first shouldBe 404
            request(bound.url(), "POST").first shouldBe 405
        }
        Files.exists(file) shouldBe false
        MetricsEndpoint.discover(dir) shouldBe null
    }

    @Test
    fun `scrapes inside the interval get the last page`() {
        var now = 0L
        var collections = 0
        MetricsServer(MetricsAddress.DEFAULT, { collections++; "cdc_bridge_up $collections\n" }, minIntervalMs = 5_000, clock = { now }).use { server ->
            val url = server.start().url()
            MetricsEndpoint.fetch(url) shouldBe "cdc_bridge_up 1\n"
            now = 4_999
            MetricsEndpoint.fetch(url) shouldBe "cdc_bridge_up 1\n"
            now = 5_000
            MetricsEndpoint.fetch(url) shouldBe "cdc_bridge_up 2\n"
            collections shouldBe 2
        }
    }

    @Test
    fun `a failed collection answers 500 and the next scrape tries again`() {
        var fail = true
        MetricsServer(MetricsAddress.DEFAULT, { if (fail) throw IllegalStateException("warehouse busy\ndetail") else "cdc_bridge_up 1\n" }).use { server ->
            val url = server.start().url()
            val (status, _, body) = request(url)
            status shouldBe 500
            body shouldBe "collection failed: warehouse busy\n"
            shouldThrow<IOException> { MetricsEndpoint.fetch(url) }.message shouldContain "answered 500"
            fail = false
            MetricsEndpoint.fetch(url) shouldBe "cdc_bridge_up 1\n"
        }
    }

    @Test
    fun `addresses are host and port, the default a free loopback port, off turns the endpoint off`() {
        MetricsAddress.fromSetting(null) shouldBe MetricsAddress.DEFAULT
        MetricsAddress.fromSetting(" ") shouldBe MetricsAddress.DEFAULT
        MetricsAddress.fromSetting("off") shouldBe null
        MetricsAddress.fromSetting("OFF") shouldBe null
        MetricsAddress.parse("0.0.0.0:9187") shouldBe MetricsAddress("0.0.0.0", 9187)
        MetricsAddress.parse("9187") shouldBe MetricsAddress("127.0.0.1", 9187)
        MetricsAddress.parse("[::1]:9187") shouldBe MetricsAddress("::1", 9187)
        MetricsAddress("::1", 9187).url() shouldBe "http://[::1]:9187/metrics"
        shouldThrow<IllegalArgumentException> { MetricsAddress.parse("localhost:99999") }
        shouldThrow<IllegalArgumentException> { MetricsAddress.parse("a:b:c") }
    }

    @Test
    fun `an unreadable address file is no endpoint`(@TempDir dir: Path) {
        Files.writeString(dir.resolve(MetricsServer.ADDRESS_FILE), "not an address\n")
        MetricsEndpoint.discover(dir) shouldBe null
    }
}
