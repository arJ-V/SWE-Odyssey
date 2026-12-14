package com.fernbrook.cdc.policy

import com.fernbrook.cdc.core.PgTypes

/** Source column types to DuckDB column types, for `raw` and `hist` (ADR 0002). */
object SchemaMap {
    fun duckType(typeOid: Int, typmod: Int): String = when (typeOid) {
        PgTypes.BOOL -> "BOOLEAN"
        PgTypes.INT2 -> "SMALLINT"
        PgTypes.INT4 -> "INTEGER"
        PgTypes.INT8, PgTypes.OID -> "BIGINT"
        PgTypes.FLOAT4 -> "FLOAT"
        PgTypes.FLOAT8 -> "DOUBLE"
        PgTypes.NUMERIC -> {
            val p = PgTypes.numericPrecision(typmod)
            val s = PgTypes.numericScale(typmod)
            if (p == null || s == null) "DOUBLE" else "DECIMAL(${minOf(p, 38)},$s)"
        }
        PgTypes.DATE -> "DATE"
        PgTypes.TIMESTAMP -> "TIMESTAMP"
        PgTypes.TIMESTAMPTZ -> "TIMESTAMPTZ"
        PgTypes.UUID -> "UUID"
        PgTypes.BYTEA -> "BLOB"
        PgTypes.JSON, PgTypes.JSONB -> "JSON"
        PgTypes.TEXT_ARRAY -> "VARCHAR[]"
        PgTypes.INT4_ARRAY -> "INTEGER[]"
        PgTypes.INT8_ARRAY -> "BIGINT[]"
        else -> "VARCHAR"
    }

    /** The warehouse type of a column under its decision: masked columns are text. */
    fun warehouseType(decision: Decision, typeOid: Int, typmod: Int): String = when (decision) {
        Decision.Allow -> duckType(typeOid, typmod)
        else -> "VARCHAR"
    }
}
