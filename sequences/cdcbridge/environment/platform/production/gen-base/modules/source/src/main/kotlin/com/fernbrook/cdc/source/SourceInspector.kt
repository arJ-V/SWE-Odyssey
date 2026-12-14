package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn

data class SlotInfo(
    val name: String,
    val plugin: String,
    val database: String?,
    val active: Boolean,
    val confirmedFlush: Lsn?,
    val restart: Lsn?,
    val walStatus: String?,
)

data class PublicationInfo(
    val name: String,
    val publish: List<String>,
    val viaRoot: Boolean,
    val tables: List<String>,
)

data class ColumnInfo(val name: String, val type: String, val typeOid: Int, val typmod: Int, val notNull: Boolean, val default: String?)

data class IndexInfo(val name: String, val unique: Boolean, val primary: Boolean, val columns: List<String>, val definition: String)

data class RelationInfo(
    val qualifiedName: String,
    val kind: String,
    val replicaIdentity: String,
    val identityIndex: String?,
    val columns: List<ColumnInfo>,
    val indexes: List<IndexInfo>,
    val partitions: List<String>,
    val viewDefinition: String?,
    val rows: Long,
) {
    val primaryKey: List<String>? get() = indexes.firstOrNull { it.primary }?.columns
}

/** Read-only inspection of the source: slots, publications, relations, the DBA interface. */
class SourceInspector(private val source: Source) {

    fun slots(): List<SlotInfo> = source.use { c ->
        c.rows(
            "SELECT slot_name, plugin, database, active::text, confirmed_flush_lsn::text, restart_lsn::text, wal_status " +
                "FROM pg_replication_slots ORDER BY slot_name"
        ).map {
            SlotInfo(it["slot_name"]!!, it["plugin"] ?: "", it["database"], it["active"] == "true",
                Lsn.parseOrNull(it["confirmed_flush_lsn"]), Lsn.parseOrNull(it["restart_lsn"]), it["wal_status"])
        }
    }

    fun slot(name: String): SlotInfo? = slots().firstOrNull { it.name == name }

    fun publications(): List<PublicationInfo> = source.use { c ->
        c.rows("SELECT pubname, pubinsert::text, pubupdate::text, pubdelete::text, pubtruncate::text, pubviaroot::text FROM pg_publication ORDER BY 1")
            .map { p ->
                val publish = listOf("insert", "update", "delete", "truncate").filter { op -> p["pub$op"] == "true" }
                val tables = c.rows(
                    "SELECT schemaname || '.' || tablename AS t FROM pg_publication_tables WHERE pubname = ? ORDER BY 1", p["pubname"]
                ).map { it["t"]!! }
                PublicationInfo(p["pubname"]!!, publish, p["pubviaroot"] == "true", tables)
            }
    }

    fun publication(name: String): PublicationInfo? = publications().firstOrNull { it.name == name }

    fun describe(qualifiedName: String): RelationInfo = source.use { c ->
        val rel = c.rows(
            "SELECT c.oid::text AS oid, c.relkind::text AS kind, c.relreplident::text AS ident, c.reltuples::bigint::text AS rows " +
                "FROM pg_class c WHERE c.oid = to_regclass(?)", qualifiedName
        ).firstOrNull() ?: throw IllegalArgumentException("no relation $qualifiedName at the source")
        val oid = rel["oid"]!!.toLong()
        val columns = c.rows(
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod) AS type, a.atttypid::int::text AS oid, a.atttypmod::text AS typmod, " +
                "a.attnotnull::text AS notnull, pg_get_expr(d.adbin, d.adrelid) AS dflt " +
                "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum " +
                "WHERE a.attrelid = ? AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum", oid
        ).map { ColumnInfo(it["attname"]!!, it["type"]!!, it["oid"]!!.toInt(), it["typmod"]!!.toInt(), it["notnull"] == "true", it["dflt"]) }
        val indexes = c.rows(
            "SELECT i.relname AS name, x.indisunique::text AS uniq, x.indisprimary::text AS pk, x.indisreplident::text AS ident, " +
                "pg_get_indexdef(x.indexrelid) AS def, " +
                "(SELECT string_agg(a.attname, ',' ORDER BY k.ord) FROM unnest(x.indkey) WITH ORDINALITY k(attnum, ord) " +
                " JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = k.attnum) AS cols " +
                "FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE x.indrelid = ? ORDER BY 1", oid
        )
        val identityIndex = indexes.firstOrNull { it["ident"] == "true" }?.get("name")
        val partitions = c.rows(
            "SELECT inhrelid::regclass::text AS p FROM pg_inherits WHERE inhparent = ? ORDER BY 1", oid
        ).map { it["p"]!! }
        val view = if (rel["kind"] == "v" || rel["kind"] == "m") {
            c.rows("SELECT pg_get_viewdef(?::oid, true) AS d", oid).first()["d"]
        } else null
        RelationInfo(
            qualifiedName,
            when (rel["kind"]) { "r" -> "table"; "p" -> "partitioned table"; "v" -> "view"; "m" -> "materialized view"; else -> rel["kind"]!! },
            when (rel["ident"]) { "d" -> "default"; "n" -> "nothing"; "f" -> "full"; "i" -> "index"; else -> rel["ident"]!! },
            identityIndex,
            columns,
            indexes.map { IndexInfo(it["name"]!!, it["uniq"] == "true", it["pk"] == "true", (it["cols"] ?: "").split(',').filter { s -> s.isNotEmpty() }, it["def"]!!) },
            partitions,
            view,
            rel["rows"]!!.toLong(),
        )
    }

    /** The functions the storefront's DBAs granted the data team (schema `cdc_admin`). */
    fun adminFunctions(): List<String> = source.use { c ->
        c.rows(
            "SELECT p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')' AS f, " +
                "coalesce(obj_description(p.oid, 'pg_proc'), '') AS d " +
                "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'cdc_admin' ORDER BY 1"
        ).map { r -> "cdc_admin." + r["f"] + (r["d"]?.takeIf { it.isNotEmpty() }?.let { "  -- $it" } ?: "") }
    }
}
