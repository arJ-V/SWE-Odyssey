package com.fernbrook.cdc.warehouse

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldStartWith
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import java.nio.file.Files
import java.nio.file.Path

class AdminProtocolTest {
    private val dir: Path = Files.createTempDirectory("cdcadm")
    private val socket: Path = dir.resolve("a.sock")
    private val closers = ArrayList<AutoCloseable>()

    @AfterEach
    fun cleanup() {
        closers.reversed().forEach { runCatching { it.close() } }
        dir.toFile().deleteRecursively()
    }

    private fun warehouse(): Warehouse = Warehouse.inMemory().also {
        closers += it
        it.executeScript(
            """
            CREATE SCHEMA raw;
            CREATE TABLE raw.notes (id BIGINT PRIMARY KEY, body VARCHAR, amount DECIMAL(12,2));
            INSERT INTO raw.notes VALUES (1, 'plain', 10.50), (2, NULL, NULL), (3, 'tab'||chr(9)||'and'||chr(10)||'line', 0.05),
                (4, 'NULL', 1.00), (5, 'back\slash \N', 2.00);
            """.trimIndent(),
        )
    }

    /** The bridge's server with the given handler, as `cdcctl run` starts it. */
    private fun serve(handler: (String) -> String) {
        val server = AdminSocketServer(socket, handler)
        server.start()
        closers += server
    }

    @Test
    fun `requests carry their options in a comment and decode back`() {
        val r = AdminRequest("SELECT 1\n-- trailing\n", timeoutMs = 2500, maxRows = 10)
        r.encode() shouldBe "/*cdc-admin v2 timeout_ms=2500 max_rows=10*/ SELECT 1"
        AdminRequest.decode(r.encode()) shouldBe AdminRequest("SELECT 1", 2500, 10)
        AdminRequest.decode("SELECT 2") shouldBe AdminRequest("SELECT 2", version = 1)
        AdminRequest("SELECT 3", version = 1).encode() shouldBe "SELECT 3"
        shouldThrow<IllegalArgumentException> { AdminRequest.decode("/*cdc-admin v3*/ SELECT 1") }
        shouldThrow<IllegalArgumentException> { AdminRequest.decode("/*cdc-admin v2 colour=7*/ SELECT 1") }
    }

    @Test
    fun `escaping round-trips every awkward value`() {
        for (v in listOf("a", "", "NULL", "\\N", "t\tn\nr\r", "\\", "a\\tb")) AdminEscape.uncell(AdminEscape.cell(v)) shouldBe v
        AdminEscape.cell(null) shouldBe "\\N"
        AdminEscape.uncell("\\N") shouldBe null
    }

    @Test
    fun `version 1 answers rejoin a value that broke its row`() {
        val a = AdminAnswer.parse("OK\nid\tbody\n1\tone\n2\tfirst\nsecond\n3\tNULL\n")
        a.version shouldBe 1
        a.table.rows shouldBe listOf(listOf("1", "one"), listOf("2", "first\nsecond"), listOf("3", null))
    }

    @Test
    fun `version 2 answers arrive behind the server's own status line`() {
        val body = "OK v2\nid\tbody\n1\t\\N\n#end rows=1 truncated=1 elapsed_ms=4\n"
        for (text in listOf(body, "OK\n$body")) {
            val a = AdminAnswer.parse(text)
            a.version shouldBe 2
            a.table shouldBe ResultTable(listOf("id", "body"), listOf(listOf("1", null)), truncated = true)
            a.elapsedMs shouldBe 4
        }
        shouldThrow<IllegalStateException> { AdminAnswer.parse("OK v2\nid\n1\n") }
        val e = shouldThrow<AdminRequestException> { AdminAnswer.parse("OK\nERROR v2 timeout\ncancelled") }
        e.code shouldBe AdminErrorCode.TIMEOUT
        shouldThrow<IllegalStateException> { AdminAnswer.parse("ERROR\nCatalog Error: no table") }.message shouldBe "Catalog Error: no table"
    }

    @Test
    fun `the new handler answers the old client as the old handler did`() {
        val wh = warehouse()
        val sql = "SELECT id, body, amount FROM raw.notes WHERE id IN (1, 2, 4) ORDER BY id"
        val old = Tsv.of(wh, sql)
        val handler = AdminHandler(wh).also { closers += it }
        serve(handler)
        AdminSocketClient.query(socket, sql) shouldBe old
    }

    @Test
    fun `the new client reads exact values through the new handler`() {
        val wh = warehouse()
        serve(AdminHandler(wh).also { closers += it })
        val t = AdminClient(socket).query("SELECT id, body, amount FROM raw.notes ORDER BY id")
        t.columns shouldContainExactly listOf("id", "body", "amount")
        t.values("body") shouldBe listOf("plain", null, "tab\tand\nline", "NULL", "back\\slash \\N")
        t.values("amount") shouldBe listOf("10.50", null, "0.05", "1.00", "2.00")
        t.truncated shouldBe false
    }

    @Test
    fun `the new client reads what an old handler sends`() {
        val wh = warehouse()
        serve { sql -> synchronized(wh) { Tsv.of(wh, sql) } }
        val t = AdminClient(socket).query("SELECT id, body FROM raw.notes WHERE id <= 2 ORDER BY id")
        t.rows shouldBe listOf(listOf("1", "plain"), listOf("2", null))
    }

    @Test
    fun `row caps truncate and say so`() {
        val wh = warehouse()
        serve(AdminHandler(wh, AdminLimits(defaultMaxRows = 2)).also { closers += it })
        val client = AdminClient(socket)
        client.query("SELECT id FROM raw.notes ORDER BY id").let {
            it.rows.size shouldBe 2
            it.truncated shouldBe true
        }
        client.query("SELECT id FROM raw.notes ORDER BY id", maxRows = 10).truncated shouldBe false
    }

    @Test
    fun `a statement past its deadline is cancelled and the next one runs`() {
        val wh = warehouse()
        serve(AdminHandler(wh).also { closers += it })
        val client = AdminClient(socket)
        val e = shouldThrow<AdminRequestException> {
            client.query("SELECT count(*) FROM range(0, 50000000000) a(i) WHERE i % 7 = 3", timeoutMs = 300)
        }
        e.code shouldBe AdminErrorCode.TIMEOUT
        e.message shouldContain "cancelled"
        client.query("SELECT count(*) AS n FROM raw.notes").single() shouldBe "5"
    }

    @Test
    fun `sql errors come back as errors, not rows`() {
        val wh = warehouse()
        serve(AdminHandler(wh).also { closers += it })
        val e = shouldThrow<AdminRequestException> { AdminClient(socket).query("SELECT * FROM raw.nothing_here") }
        e.code shouldBe AdminErrorCode.SQL
        e.message shouldContain "nothing_here"
    }

    @Test
    fun `the client gives up on a server that never answers`() {
        serve { _ -> Thread.sleep(5_000); "" }
        val e = shouldThrow<AdminTimeoutException> { AdminClient(socket, graceMs = 100).query("SELECT 1", timeoutMs = 200) }
        e.message shouldStartWith "no answer from the bridge within 300 ms"
    }

    @Test
    fun `socket states tell a live bridge from a stale file`() {
        AdminClient(socket).state() shouldBe SocketState.ABSENT
        Files.createFile(socket)
        AdminClient(socket).state() shouldBe SocketState.STALE
        Files.delete(socket)
        serve { "" }
        AdminClient(socket).state() shouldBe SocketState.LIVE
    }

    @Test
    fun `readers pick the socket when a bridge answers, else the file`() {
        val file = dir.resolve("w.duckdb")
        Warehouse.open(file).use { it.executeScript("CREATE SCHEMA raw; CREATE TABLE raw.t (id INTEGER); INSERT INTO raw.t VALUES (7)") }
        WarehouseReaders.open(file, socket).use { r ->
            r.via shouldStartWith "from "
            r.scalar("SELECT id FROM raw.t") shouldBe "7"
        }
        val wh = Warehouse.open(file).also { closers += it }
        serve(AdminHandler(wh).also { closers += it })
        WarehouseReaders.open(file, socket).use { r ->
            r.via shouldBe "via the bridge's admin socket"
            r.scalar("SELECT id FROM raw.t") shouldBe "7"
        }
    }
}
