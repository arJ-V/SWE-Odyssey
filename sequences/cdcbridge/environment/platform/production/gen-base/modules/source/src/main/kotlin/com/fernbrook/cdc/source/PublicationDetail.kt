package com.fernbrook.cdc.source

import java.sql.Connection

/**
 * A table added to a publication by name (`pg_publication_rel`). Since Postgres 15 a member may
 * carry a column list (only those columns are sent) and a row filter (only matching rows are
 * sent); the bridge assumes neither, so a report shows them when they are there.
 */
data class PublicationMember(
    val relation: String,
    val kind: String,
    val columns: List<String>?,
    val rowFilter: String?,
)

/**
 * A publication in full: what it publishes, how partitions appear in it, the tables added by name,
 * the schemas added whole (Postgres 15, `FOR TABLES IN SCHEMA`), and the tables it effectively
 * covers as `pg_publication_tables` lists them. With `publish_via_partition_root` off,
 * [effective] lists a partitioned table's leaf partitions rather than the table itself, and their
 * changes reach a subscriber under the leaves' names.
 */
data class PublicationDetail(
    val name: String,
    val owner: String,
    val allTables: Boolean,
    val publish: List<String>,
    val viaRoot: Boolean,
    val members: List<PublicationMember>,
    val schemas: List<String>,
    val effective: List<String>,
    /** For each effective table that is a partition, the partitioned table at the top of its tree. */
    val roots: Map<String, String> = emptyMap(),
) {
    /** The table a change of [effectiveTable] belongs to: its partition root, or itself. */
    fun rootOf(effectiveTable: String): String = roots[effectiveTable] ?: effectiveTable

    fun publishes(op: String): Boolean = op in publish

    /** True when the publication sends old-tuple identities: UPDATE or DELETE is published. */
    val needsIdentity: Boolean get() = publishes("update") || publishes("delete")

    fun member(relation: String): PublicationMember? = members.firstOrNull { it.relation == relation }

    fun info(): PublicationInfo = PublicationInfo(name, publish, viaRoot, effective)
}

/** Reads publications from the catalogs, which every role may read. */
object PublicationReader {
    val OPERATIONS = listOf("insert", "update", "delete", "truncate")

    fun names(c: Connection): List<String> = c.rows("SELECT pubname FROM pg_publication ORDER BY 1").map { it["pubname"]!! }

    fun read(c: Connection, name: String, serverVersionNum: Int): PublicationDetail? {
        val p = c.rows(
            "SELECT oid::text, pubname, pg_get_userbyid(pubowner) AS owner, puballtables::text AS alltables, " +
                "pubinsert::text, pubupdate::text, pubdelete::text, pubtruncate::text, pubviaroot::text " +
                "FROM pg_publication WHERE pubname = ?", name,
        ).firstOrNull() ?: return null
        val oid = p["oid"]!!.toLong()
        val newer = serverVersionNum >= 150000
        val columnList = if (newer) {
            "(SELECT string_agg(a.attname, ',' ORDER BY a.attnum) FROM pg_attribute a " +
                "WHERE a.attrelid = pr.prrelid AND a.attnum = ANY (pr.prattrs))"
        } else "NULL"
        val filter = if (newer) "pg_get_expr(pr.prqual, pr.prrelid)" else "NULL"
        val members = c.rows(
            "SELECT n.nspname || '.' || c.relname AS rel, c.relkind::text AS kind, $columnList AS cols, $filter AS qual " +
                "FROM pg_publication_rel pr JOIN pg_class c ON c.oid = pr.prrelid JOIN pg_namespace n ON n.oid = c.relnamespace " +
                "WHERE pr.prpubid = ? ORDER BY 1", oid,
        ).map {
            PublicationMember(it["rel"]!!, RelationKinds.label(it["kind"]!!), it["cols"]?.split(','), it["qual"])
        }
        val schemas = if (newer) {
            c.rows(
                "SELECT n.nspname FROM pg_publication_namespace pn JOIN pg_namespace n ON n.oid = pn.pnnspid " +
                    "WHERE pn.pnpubid = ? ORDER BY 1", oid,
            ).map { it["nspname"]!! }
        } else emptyList()
        val effectiveRows = c.rows(
            "SELECT pt.schemaname || '.' || pt.tablename AS t, " +
                "CASE WHEN c.relispartition THEN (SELECT rn.nspname || '.' || rc.relname FROM pg_class rc " +
                "JOIN pg_namespace rn ON rn.oid = rc.relnamespace WHERE rc.oid = pg_partition_root(c.oid)) END AS root " +
                "FROM pg_publication_tables pt JOIN pg_namespace n ON n.nspname = pt.schemaname " +
                "JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = pt.tablename " +
                "WHERE pt.pubname = ? ORDER BY 1", name,
        )
        val effective = effectiveRows.map { it["t"]!! }
        val roots = effectiveRows.mapNotNull { r -> r["root"]?.let { r["t"]!! to it } }.toMap()
        return PublicationDetail(
            name = p["pubname"]!!,
            owner = p["owner"] ?: "",
            allTables = p["alltables"] == "true",
            publish = OPERATIONS.filter { op -> p["pub$op"] == "true" },
            viaRoot = p["pubviaroot"] == "true",
            members = members,
            schemas = schemas,
            effective = effective,
            roots = roots,
        )
    }
}

/** `pg_class.relkind` letters as the reports print them; the same words `source describe` uses. */
object RelationKinds {
    fun label(kind: String): String = when (kind) {
        "r" -> "table"
        "p" -> "partitioned table"
        "v" -> "view"
        "m" -> "materialized view"
        "f" -> "foreign table"
        else -> kind
    }
}
