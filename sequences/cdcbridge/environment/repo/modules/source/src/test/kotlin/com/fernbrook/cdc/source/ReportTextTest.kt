package com.fernbrook.cdc.source

import com.fernbrook.cdc.source.HealthFixtures.pk
import com.fernbrook.cdc.source.HealthFixtures.table
import com.fernbrook.cdc.source.HealthFixtures.unique
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import java.math.BigDecimal

class ReportTextTest {
    @Test
    fun `columns align to the widest cell and lines carry no trailing blanks`() {
        val t = TextTable(listOf("slot", "role", "wal_status"))
        t.row("a", "bridge", "reserved")
        t.row("longer_name", "other", null)
        t.render() shouldBe
            "  slot         role    wal_status\n" +
            "  a            bridge  reserved\n" +
            "  longer_name  other   -\n"
    }

    @Test
    fun `a row of the wrong width is refused`() {
        shouldThrow<IllegalArgumentException> { TextTable(listOf("a", "b")).row("only one") }
    }

    @Test
    fun `json keeps insertion order, indents, and keeps scalar lists on one line`() {
        val text = PrettyJson.write(linkedMapOf("z" to 1, "a" to listOf("x", "y"), "m" to linkedMapOf("k" to null), "e" to emptyList<Any>()))
        text shouldBe "{\n  \"z\": 1,\n  \"a\": [\"x\", \"y\"],\n  \"m\": {\n    \"k\": null\n  },\n  \"e\": []\n}\n"
    }

    @Test
    fun `json escapes strings and prints decimals exactly`() {
        val text = PrettyJson.write(listOf(mapOf("s" to "a\"b\\c\nd\u0001"), BigDecimal("12.3400"), 1.5, Double.NaN, true))
        text shouldContain "\"a\\\"b\\\\c\\nd\\u0001\""
        text shouldContain "12.3400"
        text shouldContain "1.5"
        text shouldContain "null"
        text shouldNotContain "NaN"
    }

    @Test
    fun `describe json gives the identity reading next to the catalog facts`() {
        val info = RelationInfo(
            qualifiedName = "app.parts", kind = "table", replicaIdentity = "default", identityIndex = null,
            columns = listOf(
                ColumnInfo("widget_id", "bigint", 20, -1, true, null),
                ColumnInfo("part_no", "integer", 23, -1, true, null),
                ColumnInfo("qty", "numeric(10,2)", 1700, 655366, false, "0"),
            ),
            indexes = listOf(IndexInfo("parts_uk", true, false, listOf("widget_id", "part_no"),
                "CREATE UNIQUE INDEX parts_uk ON app.parts USING btree (widget_id, part_no)")),
            partitions = emptyList(), viewDefinition = null, rows = 120,
        )
        val identity = table("app.parts", columns = listOf("widget_id", "part_no", "qty"),
            indexes = listOf(unique("parts_uk", "widget_id", "part_no"), unique("parts_qty_uk", "qty", notNull = false)))
        val json = RelationJson.render(RelationDescription(info, identity, listOf("pub_test")))
        json shouldContain "\"relation\": \"app.parts\""
        json shouldContain "\"primary_key\": null"
        json shouldContain "\"typmod\": 655366"
        json shouldContain "\"publications\": [\"pub_test\"]"
        json shouldContain "\"old_key_columns\": null"
        json shouldContain "\"refuses_update_and_delete\": true"
        json shouldContain "\"index\": \"parts_uk\""
        json shouldContain "\"why\": [\"over a nullable column\"]"
        json shouldContain "\"partitions_without_identity\": null"
        json shouldContain "\"view_definition\": null"
    }

    @Test
    fun `describe json of a view has no identity block`() {
        val info = RelationInfo("app.widget_names", "view", "nothing", null, listOf(ColumnInfo("name", "text", 25, -1, false, null)),
            emptyList(), emptyList(), " SELECT widgets.name\n   FROM app.widgets;", 0)
        val doc = RelationJson.document(RelationDescription(info, null, emptyList()))
        doc["identity"] shouldBe null
        (doc["view_definition"] as String) shouldContain "FROM app.widgets"
        doc["primary_key"] shouldBe null
        table("app.x", indexes = listOf(pk("x_pkey", "id"))).primaryKey!!.name shouldBe "x_pkey"
    }
}
