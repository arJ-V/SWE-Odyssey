package com.fernbrook.cdc.observe

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class ExpositionTest {
    private fun families() = listOf(
        MetricFamily.gauge("cdc_slot_lag_bytes", "Bytes behind.", "slot", "role")
            .add(4096, "rh_spring", "rehearsal")
            .add(0, "bridge_test", "bridge")
            .build(),
        MetricFamily.counter("cdc_changes_applied_total", "Row changes.", "slot").add(1_234_567, "bridge_test").build(),
        MetricFamily.gauge("cdc_bridge_up", "1 while it runs.").add(true).build(),
    )

    @Test
    fun `families are written sorted by name, samples by label values`() {
        ExpositionWriter.write(families()) shouldBe """
            # HELP cdc_bridge_up 1 while it runs.
            # TYPE cdc_bridge_up gauge
            cdc_bridge_up 1
            # HELP cdc_changes_applied_total Row changes.
            # TYPE cdc_changes_applied_total counter
            cdc_changes_applied_total{slot="bridge_test"} 1234567
            # HELP cdc_slot_lag_bytes Bytes behind.
            # TYPE cdc_slot_lag_bytes gauge
            cdc_slot_lag_bytes{slot="bridge_test",role="bridge"} 0
            cdc_slot_lag_bytes{slot="rh_spring",role="rehearsal"} 4096

        """.trimIndent()
    }

    @Test
    fun `a family without samples keeps its help and type lines`() {
        val text = ExpositionWriter.write(listOf(MetricFamily.gauge("cdc_slot_active", "Connected.", "slot").build()))
        text shouldBe "# HELP cdc_slot_active Connected.\n# TYPE cdc_slot_active gauge\n"
    }

    @Test
    fun `label values and help text are escaped`() {
        val f = MetricFamily.gauge("cdc_info", "Line one\nback\\slash", "label").add(1, "a \"quoted\"\nvalue\\").build()
        val text = ExpositionWriter.write(listOf(f))
        text shouldContain "# HELP cdc_info Line one\\nback\\\\slash\n"
        text shouldContain "cdc_info{label=\"a \\\"quoted\\\"\\nvalue\\\\\"} 1\n"
        ExpositionParser.parse(text).single() shouldBe f
    }

    @Test
    fun `numbers are written the way the format spells them`() {
        ExpositionWriter.number(42.0) shouldBe "42"
        ExpositionWriter.number(-3.0) shouldBe "-3"
        ExpositionWriter.number(0.25) shouldBe "0.25"
        ExpositionWriter.number(1.7409024E9) shouldBe "1740902400"
        ExpositionWriter.number(1740902400.125) shouldBe "1740902400.125"
        ExpositionWriter.number(Double.NaN) shouldBe "NaN"
        ExpositionWriter.number(Double.POSITIVE_INFINITY) shouldBe "+Inf"
        ExpositionWriter.number(Double.NEGATIVE_INFINITY) shouldBe "-Inf"
        // A position: 3/1B000000 is exact as a double.
        ExpositionWriter.number(0x31B000000L.toDouble()) shouldBe "13337886720"
    }

    @Test
    fun `what the writer emits parses back to the same families`() {
        val parsed = ExpositionParser.parse(ExpositionWriter.write(families()))
        parsed.sortedBy { it.name }.map { it.copy(samples = it.samples.sortedBy { s -> s.labels.joinToString() }) } shouldBe
            families().sortedBy { it.name }.map { it.copy(samples = it.samples.sortedBy { s -> s.labels.joinToString() }) }
    }

    @Test
    fun `the parser takes what other exporters write`() {
        val text = """
            # A comment line.
            # HELP process_open_fds Number of open file descriptors.
            # TYPE process_open_fds gauge
            process_open_fds 31 1740902400000
            http_requests{code="200", method="get"} 1027
            http_requests{method="post",code="400",} 3
            go_info{version="go1.22.4"} 1
            temperature -Inf
        """.trimIndent()
        val parsed = ExpositionParser.parse(text).associateBy { it.name }
        parsed.getValue("process_open_fds").samples.single().value shouldBe 31.0
        parsed.getValue("process_open_fds").type shouldBe MetricType.GAUGE
        val http = parsed.getValue("http_requests")
        http.type shouldBe MetricType.UNTYPED
        http.labelNames shouldBe listOf("code", "method")
        http.value("code" to "400", "method" to "post") shouldBe 3.0
        parsed.getValue("temperature").samples.single().value shouldBe Double.NEGATIVE_INFINITY
    }

    @Test
    fun `malformed input is refused with its line`() {
        shouldThrow<IllegalArgumentException> { ExpositionParser.parse("cdc_x{slot=unquoted} 1") }.message shouldContain "line 1"
        shouldThrow<IllegalArgumentException> { ExpositionParser.parse("cdc_x 1\ncdc_x{slot=\"a\"} 2") }.message shouldContain "line 2"
        shouldThrow<IllegalArgumentException> { ExpositionParser.parse("cdc_x one") }.message shouldContain "not a value"
        shouldThrow<IllegalArgumentException> { ExpositionParser.parse("cdc_x 1\n# TYPE cdc_x gauge") }.message shouldContain "after its samples"
    }

    @Test
    fun `families check their own rules`() {
        shouldThrow<IllegalArgumentException> { MetricFamily.counter("cdc_changes_applied", "x").build() }.message shouldContain "_total"
        shouldThrow<IllegalArgumentException> { MetricFamily.counter("cdc_x_total", "x").add(-1).build() }
        shouldThrow<IllegalArgumentException> { MetricFamily.gauge("cdc-x", "x").build() }
        shouldThrow<IllegalArgumentException> { MetricFamily.gauge("cdc_x", "x", "__name").build() }
        shouldThrow<IllegalArgumentException> { MetricFamily.gauge("cdc_x", "x", "slot").add(1, "a").add(2, "a").build() }
        shouldThrow<IllegalArgumentException> { MetricFamily.gauge("cdc_x", "x", "slot", "role").add(1, "a").build() }
    }
}
