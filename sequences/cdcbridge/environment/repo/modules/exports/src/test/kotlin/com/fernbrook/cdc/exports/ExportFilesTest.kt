package com.fernbrook.cdc.exports

import com.fernbrook.cdc.marts.MartBuilder
import com.fernbrook.cdc.testkit.ScratchWarehouse
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContainAll
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Files
import java.nio.file.Path
import java.time.LocalDate

/**
 * The export writer itself, and the header each of the first four exports has always had: their
 * files are imported by systems outside the data team (finance's ledger, legal's archive, the
 * marketplace, the helpdesk), so the header is a contract even though those definitions predate
 * `columns:`. A change under an export must keep its header and the meaning of every column.
 */
class ExportFilesTest {
    private val wh = ScratchWarehouse.create().also { MartBuilder.build(it) }

    @TempDir
    lateinit var dir: Path

    @AfterEach
    fun close() = wh.close()

    private fun write(name: String, date: String): List<String> {
        val out = dir.resolve(name).resolve("$date.csv")
        Exports.write(wh, name, LocalDate.parse(date), out)
        return Files.readAllLines(out)
    }

    @Test
    fun `the first four exports keep their headers`() {
        write("finance-ledger", "2025-03-04").first() shouldBe "kind,id,reference,currency,amount,status,booked_on"
        write("contract-archive", "2025-03-04").first() shouldBe "contract_id,customer_id,title,status,starts_on,ends_on,value,terms"
        write("catalogue-feed", "2025-03-04").first() shouldBe "product_id,sku,name,category,region,price"
        write("helpdesk-sla", "2025-03-04").first() shouldBe
            "ticket_id,channel,priority,status,phone_hash,opened_at,closed_at,minutes_to_close"
    }

    @Test
    fun `the index lists every definition, old and new`() {
        Exports.definitions().map { it.name } shouldContainAll listOf(
            "finance-ledger", "contract-archive", "catalogue-feed", "helpdesk-sla",
            "cash-flow", "vat-return", "receivables-detail", "price-changes", "renewals-due",
        )
        Exports.definitions().all { it.owner.isNotEmpty() && it.description.isNotEmpty() } shouldBe true
    }

    @Test
    fun `values with commas, quotes or new lines are quoted, NULL is empty`() {
        wh.execute(
            "INSERT INTO raw.contracts (id, customer_id, title, status, terms, value, starts_on, ends_on) VALUES " +
                "(1, 101, 'Paper, A4', 'active', 'Clause \"1\"\nClause 2', 10.00, '2025-01-01', '2025-12-31'), " +
                "(2, 102, 'Toner', 'draft', NULL, 20.00, '2025-02-01', '2026-01-31'), " +
                "(3, 103, 'Later', 'draft', NULL, 30.00, '2025-06-01', '2026-05-31')",
        )
        val text = Files.readString(dir.resolve("archive.csv").also { Exports.write(wh, "contract-archive", LocalDate.parse("2025-03-04"), it) })
        text shouldContain "1,101,\"Paper, A4\",active,2025-01-01,2025-12-31,10.00,\"Clause \"\"1\"\"\nClause 2\"\n"
        text shouldContain "2,102,Toner,draft,2025-02-01,2026-01-31,20.00,\n"
        text.lines().none { it.startsWith("3,") } shouldBe true
    }

    @Test
    fun `the finance ledger books the date's invoices and captures`() {
        wh.execute(
            "INSERT INTO raw.invoices (id, number, currency, total_amount, status, issued_at) VALUES " +
                "(1, 'INV-1', 'GBP', 120.00, 'issued', '2025-03-04 12:00:00+00'), (2, 'INV-2', 'GBP', 60.00, 'issued', '2025-03-05 12:00:00+00')",
        )
        wh.execute(
            "INSERT INTO raw.payments (id, invoice_id, amount, status, captured_at) VALUES " +
                "(10, 1, 120.00, 'captured', '2025-03-04 12:00:00+00'), (11, 2, 60.00, 'authorized', NULL)",
        )
        write("finance-ledger", "2025-03-04").drop(1) shouldBe listOf(
            "invoice,1,INV-1,GBP,120.00,issued,2025-03-04",
            "payment,10,1,,120.00,captured,2025-03-04",
        )
    }

    @Test
    fun `an unknown export is refused by name`() {
        shouldThrow<IllegalArgumentException> { Exports.load("no-such-export") }.message shouldBe "no export named 'no-such-export'"
    }

    @Test
    fun `every definition plans against the empty warehouse`() {
        Exports.validate(wh) shouldBe Exports.definitions().size
    }
}
