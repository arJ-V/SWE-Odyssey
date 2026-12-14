package com.fernbrook.cdc.core

import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class TypeCatalogTest {
    @Test
    fun `every type the codec table decodes is in the catalogue`() {
        val decoded = listOf(
            PgTypes.BOOL, PgTypes.INT2, PgTypes.INT4, PgTypes.INT8, PgTypes.OID, PgTypes.FLOAT4, PgTypes.FLOAT8,
            PgTypes.NUMERIC, PgTypes.TEXT, PgTypes.VARCHAR, PgTypes.BPCHAR, PgTypes.JSON, PgTypes.JSONB, PgTypes.UUID,
            PgTypes.DATE, PgTypes.TIMESTAMP, PgTypes.TIMESTAMPTZ, PgTypes.BYTEA, PgTypes.TEXT_ARRAY, PgTypes.INT4_ARRAY,
            PgTypes.INT8_ARRAY,
        )
        for (oid in decoded) {
            (PgTypeCatalog.byOid(oid) != null) shouldBe true
            Codecs.knows(oid) shouldBe true
        }
    }

    @Test
    fun `arrays point at their elements and back`() {
        for (t in PgTypeCatalog.all.filter { !it.isArray }) {
            val array = t.arrayOid ?: continue
            PgTypeCatalog.elementOf(array) shouldBe t.oid
            PgTypeCatalog.byOid(array)!!.name shouldBe t.name + "[]"
        }
        PgTypeCatalog.arrayOf(PgTypes.NUMERIC) shouldBe 1231
        PgTypeCatalog.byOid(1020)!!.delimiter shouldBe ';'
    }

    @Test
    fun `ranges and multiranges know their subtypes`() {
        PgTypeCatalog.subtypeOf(3906) shouldBe PgTypes.NUMERIC
        PgTypeCatalog.subtypeOf(3912) shouldBe PgTypes.DATE
        PgTypeCatalog.byOid(4532)!!.rangeOid shouldBe 3906
        PgTypeCatalog.byOid(4532)!!.isMultirange shouldBe true
        PgTypeCatalog.byOid(3906)!!.isRange shouldBe true
    }

    @Test
    fun `types by any of their names`() {
        PgTypeCatalog.byName("varchar")!!.oid shouldBe PgTypes.VARCHAR
        PgTypeCatalog.byName("character varying(80)")!!.oid shouldBe PgTypes.VARCHAR
        PgTypeCatalog.byName("NUMERIC(14,2)")!!.oid shouldBe PgTypes.NUMERIC
        PgTypeCatalog.byName("timestamp(3) with time zone")!!.oid shouldBe PgTypes.TIMESTAMPTZ
        PgTypeCatalog.byName("integer[]")!!.oid shouldBe PgTypes.INT4_ARRAY
        PgTypeCatalog.byName("_text")!!.oid shouldBe PgTypes.TEXT_ARRAY
        PgTypeCatalog.byName("char")!!.oid shouldBe PgTypes.BPCHAR
        PgTypeCatalog.byName("\"char\"")!!.oid shouldBe 18
        PgTypeCatalog.byName("no_such_type") shouldBe null
    }

    @Test
    fun `built-in and database OIDs`() {
        PgTypeCatalog.isBuiltIn(PgTypes.TEXT) shouldBe true
        PgTypeCatalog.isBuiltIn(16384) shouldBe false
        PgTypeCatalog.category(PgTypes.INTERVAL) shouldBe TypeCategory.TIMESPAN
        PgTypeCatalog.category(99999) shouldBe TypeCategory.UNKNOWN
        TypeCategory.ofCode('I') shouldBe TypeCategory.NETWORK
    }

    @Test
    fun `numeric modifiers, including negative scales`() {
        TypeModifiers.numeric(Frames.numeric(14, 2)) shouldBe TypeModifiers.NumericModifier(14, 2)
        TypeModifiers.numeric(-1) shouldBe null
        val negative = TypeModifiers.numericTypmod(5, -2)
        TypeModifiers.numeric(negative) shouldBe TypeModifiers.NumericModifier(5, -2)
        TypeModifiers.numericTypmod(12, 4) shouldBe Frames.numeric(12, 4)
        // The codec table's reading agrees for every non-negative scale.
        PgTypes.numericScale(TypeModifiers.numericTypmod(38, 10)) shouldBe 10
        PgTypes.numericPrecision(TypeModifiers.numericTypmod(38, 10)) shouldBe 38
    }

    @Test
    fun `interval modifiers`() {
        val yearToMonth = (((TypeModifiers.IntervalField.YEAR.bit or TypeModifiers.IntervalField.MONTH.bit) shl 16) or 0xFFFF)
        TypeModifiers.interval(yearToMonth) shouldBe TypeModifiers.IntervalModifier("year to month", null)
        val fullRange3 = (0x7FFF shl 16) or 3
        TypeModifiers.interval(fullRange3) shouldBe TypeModifiers.IntervalModifier(null, 3)
        TypeModifiers.interval(-1) shouldBe null
    }

    @Test
    fun `format_type output`() {
        TypeModifiers.format(PgTypes.NUMERIC, Frames.numeric(14, 2)) shouldBe "numeric(14,2)"
        TypeModifiers.format(PgTypes.NUMERIC, Frames.numeric(10, 0)) shouldBe "numeric(10,0)"
        TypeModifiers.format(PgTypes.NUMERIC, -1) shouldBe "numeric"
        TypeModifiers.format(PgTypes.VARCHAR, 84) shouldBe "character varying(80)"
        TypeModifiers.format(PgTypes.BPCHAR, 6) shouldBe "character(2)"
        TypeModifiers.format(PgTypes.BPCHAR, -1) shouldBe "bpchar"
        TypeModifiers.format(PgTypes.TIMESTAMPTZ, 3) shouldBe "timestamp(3) with time zone"
        TypeModifiers.format(PgTypes.TIMESTAMP, -1) shouldBe "timestamp without time zone"
        TypeModifiers.format(PgTypes.TIME, 0) shouldBe "time(0) without time zone"
        TypeModifiers.format(PgTypes.INTERVAL, (0x7FFF shl 16) or 3) shouldBe "interval(3)"
        val daySecond = TypeModifiers.IntervalField.DAY.bit or TypeModifiers.IntervalField.HOUR.bit or
            TypeModifiers.IntervalField.MINUTE.bit or TypeModifiers.IntervalField.SECOND.bit
        TypeModifiers.format(PgTypes.INTERVAL, (daySecond shl 16) or 0) shouldBe "interval day to second(0)"
        TypeModifiers.format(1231, Frames.numeric(12, 2)) shouldBe "numeric(12,2)[]"
        TypeModifiers.format(1560, 8) shouldBe "bit(8)"
        TypeModifiers.format(424242, -1) shouldBe "oid:424242"
    }
}
