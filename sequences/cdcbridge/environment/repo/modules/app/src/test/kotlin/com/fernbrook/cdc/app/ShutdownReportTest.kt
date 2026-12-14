package com.fernbrook.cdc.app

import com.fernbrook.cdc.apply.RunResult
import com.fernbrook.cdc.apply.SourceRestoredException
import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.observe.ExpositionParser
import com.fernbrook.cdc.observe.MetricsEndpoint
import com.fernbrook.cdc.observe.MetricsServer
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.warehouse.AdminHandler
import com.fernbrook.cdc.warehouse.Locations
import com.fernbrook.cdc.warehouse.Warehouse
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Files
import java.nio.file.Path
import java.time.Duration
import java.time.Instant

class ShutdownReportTest {
    private val started = Instant.parse("2025-03-04T06:00:00Z")
    private val stopped = Instant.parse("2025-03-04T09:12:30Z")

    private fun warehouse(): Warehouse = ScratchWarehouse.create().also { wh ->
        wh.execute("INSERT INTO meta.checkpoints VALUES ('bridge_test', ?, ?, NULL)", 0x3380000L, 0x3380000L)
        wh.execute("INSERT INTO meta.applied_batches VALUES (41, 'bridge_test', 1, 2, 1, 1, NULL)")
        wh.execute("INSERT INTO meta.applied_batches VALUES (42, 'bridge_test', 2, 3, 1, 1, NULL)")
        wh.execute("INSERT INTO meta.applied_batches VALUES (90, 'rh_spring', 2, 3, 1, 1, NULL)")
    }

    @Test
    fun `a clean stop reports the run and where the warehouse stands`() {
        warehouse().use { wh ->
            val r = ShutdownReports.of(4242, "bridge_test", started, stopped, wh, RunResult(12, 480, 3_100, 2, Lsn(0x3380000L)), null)
            r.reason shouldBe StopReason.SIGNAL
            r.committed shouldBe "0/3380000"
            r.confirmed shouldBe "0/3380000"
            r.lastBatch shouldBe 42L
            r.uptime shouldBe Duration.ofSeconds(3 * 3600 + 12 * 60 + 30)
            r.line() shouldBe "cdcbridge: stopped on request after finishing its batch after 3h12m: 12 batch(es), 480 transaction(s), " +
                "3100 change(s), 2 skipped; warehouse committed through 0/3380000, confirmed 0/3380000, last batch 42"
        }
    }

    @Test
    fun `a failure keeps the first line of its error, and a restored source is its own reason`() {
        warehouse().use { wh ->
            val failed = ShutdownReports.of(1, "bridge_test", started, stopped, wh, null, IllegalStateException("slot gone\nmore detail"))
            failed.reason shouldBe StopReason.ERROR
            failed.error shouldBe "slot gone"
            failed.batches shouldBe 0
            failed.line() shouldContain "; error: slot gone"
            ShutdownReports.of(1, "bridge_test", started, stopped, wh, null, SourceRestoredException("source restored")).reason shouldBe StopReason.SOURCE_RESTORED
        }
    }

    @Test
    fun `the report survives the trip through the file`(@TempDir dir: Path) {
        val locations = Locations(dir, emptyMap())
        ShutdownReports.read(locations) shouldBe null
        val r = ShutdownReport(4242, "bridge_test", StopReason.ERROR, started, stopped, 3, 9, 27, 0, "0/3380000", null, 42, "a \\ back\nslash")
        ShutdownReports.write(locations, r)
        ShutdownReports.read(locations) shouldBe r
        Files.readString(ShutdownReports.file(locations)) shouldContain "reason=error\n"
        Files.writeString(ShutdownReports.file(locations), "pid=oops\n")
        ShutdownReports.read(locations) shouldBe null
    }

    @Test
    fun `durations are short`() {
        ShutdownReports.duration(Duration.ofSeconds(9)) shouldBe "9s"
        ShutdownReports.duration(Duration.ofSeconds(252)) shouldBe "4m12s"
        ShutdownReports.duration(Duration.ofSeconds(11_100)) shouldBe "3h05m"
        ShutdownReports.duration(Duration.ofDays(2).plusHours(5)) shouldBe "2d05h"
        ShutdownReports.duration(Duration.ofSeconds(-3)) shouldBe "0s"
    }

    @Test
    fun `the json map has a fixed key order`() {
        val r = ShutdownReport(1, "s", StopReason.SIGNAL, started, stopped, 0, 0, 0, 0, null, null, null, null)
        r.toMap().keys.toList() shouldBe listOf(
            "pid", "slot", "reason", "started_at", "stopped_at", "uptime_seconds", "batches", "transactions", "changes",
            "skipped", "committed", "confirmed", "last_batch", "error",
        )
    }
}

class BridgeObserversTest {
    /** A working tree with just enough to make a context: tables.yaml and bridge.env. */
    private fun tree(dir: Path, metrics: String): BridgeContext {
        Files.writeString(
            dir.resolve("tables.yaml"),
            "version: 3\npublication: pub_test\ntables:\n  widgets:\n    source: app.widgets\n    key: [id]\n    columns:\n      allow: [id]\n",
        )
        Files.createDirectories(dir.resolve("deploy"))
        Files.writeString(dir.resolve("deploy/bridge.env"), "CDC_SLOT=bridge_test\nCDC_PUBLICATION=pub_test\nCDC_METRICS_ADDR=$metrics\n")
        // A source nobody listens on: the metrics then report it as unreadable, at once.
        return BridgeContext(dir, env = mapOf("PGHOST" to "127.0.0.1", "PGPORT" to "1", "PGPASSWORD" to "x"))
    }

    @Test
    fun `with the endpoint off, the stop is still reported`(@TempDir dir: Path) {
        val context = tree(dir, "off")
        ScratchWarehouse.create().use { wh ->
            BridgeObservers.start(context, wh).use { o ->
                o.metricsAddress shouldBe null
                o.stopped(RunResult(1, 2, 3, 0, Lsn.ZERO)).transactions shouldBe 2
            }
        }
        ShutdownReports.read(context.locations)?.reason shouldBe StopReason.SIGNAL
    }

    @Test
    fun `the endpoint serves the warehouse's figures while the source is away`(@TempDir dir: Path) {
        val context = tree(dir, "127.0.0.1:0")
        ScratchWarehouse.create().use { wh ->
            wh.execute("INSERT INTO meta.applied_batches VALUES (7, 'bridge_test', 1, 2, 3, 4, NULL)")
            BridgeObservers.start(context, wh).use { o ->
                val address = o.metricsAddress!!
                MetricsEndpoint.discover(context.locations.stateDir) shouldBe address
                val families = ExpositionParser.parse(MetricsEndpoint.fetch(address.url())).associateBy { it.name }
                families.getValue("cdc_bridge_up").samples.single().value shouldBe 1.0
                families.getValue("cdc_batches_applied_total").value("slot" to "bridge_test") shouldBe 1.0
                families.getValue("cdc_scrape_error").value("part" to "source") shouldBe 1.0
            }
            Files.exists(context.locations.stateDir.resolve(MetricsServer.ADDRESS_FILE)) shouldBe false
        }
    }

    @Test
    fun `the handler reader reads what the socket would`() {
        ScratchWarehouse.create().use { wh ->
            wh.execute("INSERT INTO meta.production VALUES ('7100000000000000001', NULL)")
            AdminHandler(wh).use { handler ->
                val t = HandlerReader(handler).read("SELECT system_identifier, label FROM meta.production")
                t.columns shouldBe listOf("system_identifier", "label")
                t.rows shouldBe listOf(listOf("7100000000000000001", null))
            }
        }
    }
}
