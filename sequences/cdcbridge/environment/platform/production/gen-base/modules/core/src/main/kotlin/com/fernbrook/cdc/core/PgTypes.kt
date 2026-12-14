package com.fernbrook.cdc.core

/** Type OIDs of the built-in types the shop uses (pg_type.oid; stable across Postgres releases). */
object PgTypes {
    const val BOOL = 16
    const val BYTEA = 17
    const val INT8 = 20
    const val INT2 = 21
    const val INT4 = 23
    const val TEXT = 25
    const val OID = 26
    const val JSON = 114
    const val FLOAT4 = 700
    const val FLOAT8 = 701
    const val BPCHAR = 1042
    const val VARCHAR = 1043
    const val DATE = 1082
    const val TIME = 1083
    const val TIMESTAMP = 1114
    const val TIMESTAMPTZ = 1184
    const val INTERVAL = 1186
    const val NUMERIC = 1700
    const val UUID = 2950
    const val JSONB = 3802
    const val TEXT_ARRAY = 1009
    const val INT4_ARRAY = 1007
    const val INT8_ARRAY = 1016

    private val names = mapOf(
        BOOL to "boolean", BYTEA to "bytea", INT8 to "bigint", INT2 to "smallint", INT4 to "integer",
        TEXT to "text", OID to "oid", JSON to "json", FLOAT4 to "real", FLOAT8 to "double precision",
        BPCHAR to "character", VARCHAR to "character varying", DATE to "date", TIME to "time",
        TIMESTAMP to "timestamp", TIMESTAMPTZ to "timestamp with time zone", INTERVAL to "interval",
        NUMERIC to "numeric", UUID to "uuid", JSONB to "jsonb", TEXT_ARRAY to "text[]",
        INT4_ARRAY to "integer[]", INT8_ARRAY to "bigint[]",
    )

    fun name(oid: Int): String = names[oid] ?: "oid:$oid"

    /** numeric's typmod packs precision and scale as ((p << 16) | s) + 4; -1 when unconstrained. */
    fun numericPrecision(typmod: Int): Int? = if (typmod < 4) null else ((typmod - 4) shr 16) and 0xFFFF

    fun numericScale(typmod: Int): Int? = if (typmod < 4) null else (typmod - 4) and 0xFFFF
}
