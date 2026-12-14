package com.fernbrook.cdc.testkit

import com.fernbrook.cdc.core.PgTypes
import com.fernbrook.cdc.core.TypeModifiers
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.SplittableRandom

/**
 * Invented rows for the fixture tables, as the source prints them (the text a pgoutput cell or a
 * `::text` read carries). A row depends only on its table, id and version, never on the order
 * rows are asked for, so a test can ask for row 40 of `invoices` first and get the same row as a
 * test that generated rows 1 to 100.
 *
 * Values follow the contract pages' vocabularies (statuses, channels, regions, currencies) and are
 * otherwise made up: names, places and references are generic, emails are under `.test`, and dates
 * fall in 2025 at whole minutes (no time zone moves a midday value to another day). Text values
 * stay short; a test that needs a long value writes it itself.
 */
class ShopRows(private val schema: ShopSchema = ShopSchema.load(), private val seed: Long = 20250301L) {

    /** Version 0 of row [id] of [table]: every column, key first, in the table's column order. */
    fun row(table: String, id: Long): Map<String, String?> = version(table, id, 0)

    fun rows(table: String, ids: LongRange): List<Map<String, String?>> = ids.map { row(table, it) }

    /**
     * Version [version] of row [id]: the key and every column of version 0 the same, except what an
     * ordinary edit changes: the status (when the table has one) moves along its vocabulary, an
     * amount or a text column changes, and `updated_at` moves forward by [version] hours.
     */
    fun version(table: String, id: Long, version: Int): Map<String, String?> {
        val t = schema.table(table)
        val out = LinkedHashMap<String, String?>()
        for (c in t.columns) out[c.name] = value(t, c, id, 0)
        if (version == 0) return out
        val editable = t.columns.filter { it.name !in t.key && it.name != "updated_at" && !it.name.endsWith("_id") }
        val status = editable.firstOrNull { it.name == "status" }
        if (status != null) {
            val words = VOCABULARY.getValue("${t.name}.status")
            val at = words.indexOf(out["status"]).coerceAtLeast(0)
            out["status"] = words[(at + version) % words.size]
        }
        val other = editable.filter { it.name != "status" }
        if (other.isNotEmpty()) {
            val c = other[(id.toInt() + version) % other.size]
            out[c.name] = value(t, c, id, version)
        }
        if ("updated_at" in out) out["updated_at"] = timestamp(BASE.plusMinutes(id * 37).plusHours(version.toLong()))
        return out
    }

    /** The key columns of [row] (what a Delete or an old-key tuple carries). */
    fun key(table: String, row: Map<String, String?>): Map<String, String?> = schema.table(table).key.associateWith { row[it] }

    private fun random(table: FixtureTable, column: String, id: Long, version: Int): SplittableRandom =
        SplittableRandom(seed * 31 + "${table.name}.$column".hashCode() * 1_000_003L + id * 7919 + version)

    private fun value(t: FixtureTable, c: FixtureColumn, id: Long, version: Int): String? {
        if (c.name in t.key) return id.toString()
        val r = random(t, c.name, id, version)
        VOCABULARY["${t.name}.${c.name}"]?.let { return it[r.nextInt(it.size)] }
        VOCABULARY[c.name]?.let { return it[r.nextInt(it.size)] }
        if (c.name.endsWith("_id")) return (1 + r.nextInt(400)).toString()
        return when (c.typeOid) {
            PgTypes.INT8, PgTypes.INT4, PgTypes.INT2 -> when (c.name) {
                "line_no" -> (1 + id % 6).toString()
                "qty" -> (1 + r.nextInt(12)).toString()
                else -> r.nextInt(500).toString()
            }
            PgTypes.NUMERIC -> amount(c, r, t)
            PgTypes.BOOL -> if (r.nextInt(10) == 0) "t" else "f"
            PgTypes.DATE -> DATE.format(LocalDate.of(2025, 1, 1).plusDays(((id * 3 + r.nextInt(60)) % 360)))
            PgTypes.TIMESTAMPTZ ->
                if (c.name == "updated_at") timestamp(BASE.plusMinutes(id * 37))
                else timestamp(BASE.plusMinutes(id * 37 + r.nextInt(600)))
            else -> text(t, c.name, id, r)
        }
    }

    private fun amount(c: FixtureColumn, r: SplittableRandom, t: FixtureTable): String {
        val m = TypeModifiers.numeric(c.typmod)
        val scale = m?.scale ?: 2
        if (c.name == "fx_rate") return "1." + r.nextInt(3000).toString().padStart(scale, '0').take(scale)
        val units = 1 + r.nextInt(if (t.name == "invoice_lines" || t.name == "price_lists" || t.name == "products") 300 else 2500)
        val fraction = r.nextInt(Math.max(1, Math.pow(10.0, scale.toDouble()).toInt()))
        return if (scale == 0) units.toString() else "$units.${fraction.toString().padStart(scale, '0')}"
    }

    private fun text(t: FixtureTable, column: String, id: Long, r: SplittableRandom): String = when (column) {
        "number" -> "F25/%05d".format(id)
        "sku" -> "W-%04d".format(1 + r.nextInt(900))
        "description" -> "Item ${1 + r.nextInt(900)}, ${listOf("boxed", "loose", "pallet", "sample")[r.nextInt(4)]}"
        "requester_email" -> "requester$id@inbox.test"
        "requester_phone" -> "+353 21 555 %04d".format(id % 10_000)
        "processor_ref" -> "ref-%08x".format(r.nextInt() and 0x7fffffff)
        "title" -> "Supply agreement $id"
        "name" -> "Widget $id"
        "line1" -> "${1 + r.nextInt(200)} Mill Lane"
        "line2" -> if (r.nextInt(3) == 0) "Unit ${1 + r.nextInt(20)}" else ""
        "postcode" -> "Z${r.nextInt(10)}${r.nextInt(10)} ${r.nextInt(10)}QQ"
        "terms" -> "Terms of agreement $id. Supply on account, delivery within ${1 + r.nextInt(14)} days."
        else -> "${column.replace('_', ' ')} $id"
    }

    companion object {
        /** 2025-01-06 12:00 UTC: a Monday at midday. */
        private val BASE: LocalDateTime = LocalDateTime.of(2025, 1, 6, 12, 0)
        private val STAMP: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")
        private val DATE: DateTimeFormatter = DateTimeFormatter.ISO_LOCAL_DATE

        /** A timestamptz as the source prints it in a UTC session. */
        fun timestamp(at: LocalDateTime): String = STAMP.format(at.atOffset(ZoneOffset.UTC)) + "+00"

        /** Values the contract pages name; "table.column" before "column". */
        val VOCABULARY: Map<String, List<String>> = mapOf(
            "invoices.status" to listOf("draft", "issued", "paid", "void", "credit"),
            "payments.status" to listOf("authorized", "captured", "settled", "failed"),
            "refunds.status" to listOf("completed"),
            "support_tickets.status" to listOf("open", "in_progress", "closed"),
            "contracts.status" to listOf("draft", "active", "expired"),
            "addresses.kind" to listOf("billing", "delivery"),
            "contract_events.kind" to listOf("signed", "amended", "renewed", "noted"),
            "contract_events.actor" to listOf("staff.ana", "staff.ben", "staff.cy", "contracts-sync"),
            "currency" to listOf("GBP", "EUR"),
            "method" to listOf("card"),
            "channel" to listOf("phone", "email", "web"),
            "priority" to listOf("low", "normal", "high"),
            "region" to listOf("north", "south", "west"),
            "category" to listOf("tools", "garden", "kitchen", "office", "outdoor"),
            "city" to listOf("Ashford", "Brook", "Calder", "Dunmore", "Elmstead"),
            "country" to listOf("GB", "IE", "FR", "DE", "NL"),
        )
    }
}
