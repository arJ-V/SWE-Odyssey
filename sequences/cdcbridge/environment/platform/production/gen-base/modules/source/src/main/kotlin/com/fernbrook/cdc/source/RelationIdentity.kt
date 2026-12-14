package com.fernbrook.cdc.source

import java.sql.Connection

/** `pg_class.relreplident`: what a table's UPDATE and DELETE carry as the old row's identity. */
enum class IdentityMode(val letter: String, val text: String) {
    DEFAULT("d", "default"),
    INDEX("i", "index"),
    FULL("f", "full"),
    NOTHING("n", "nothing");

    companion object {
        fun of(letter: String): IdentityMode =
            entries.firstOrNull { it.letter == letter } ?: throw IllegalArgumentException("unknown relreplident '$letter'")
    }
}

/**
 * A unique index of a table, with what Postgres checks before it accepts the index as a replica
 * identity (`ALTER TABLE ... REPLICA IDENTITY USING INDEX`): unique, not partial, not deferrable,
 * no expressions, valid, and every column NOT NULL. `cdc_admin.set_replica_identity` passes the
 * same refusals through (docs/source/dba-interface.md).
 */
data class KeyIndex(
    val name: String,
    val primary: Boolean,
    val valid: Boolean,
    val immediate: Boolean,
    val partial: Boolean,
    val expressions: Boolean,
    val columns: List<String>,
    val allNotNull: Boolean,
    val isIdentity: Boolean,
) {
    /** Why Postgres would refuse this index as an identity; empty when it would accept it. */
    fun refusals(): List<String> = buildList {
        if (!valid) add("invalid")
        if (!immediate) add("deferrable")
        if (partial) add("partial")
        if (expressions) add("on expressions")
        if (!allNotNull) add("over a nullable column")
    }

    val eligible: Boolean get() = refusals().isEmpty()

    fun describe(): String = "$name (${columns.joinToString(", ")})"
}

/** The identity of one leaf partition of a partitioned table. Postgres checks UPDATE and DELETE against the leaf. */
data class LeafIdentity(val relation: String, val mode: IdentityMode, val hasPrimaryKey: Boolean, val identityIndex: String?) {
    val refusesUpdates: Boolean
        get() = when (mode) {
            IdentityMode.FULL -> false
            IdentityMode.DEFAULT -> !hasPrimaryKey
            IdentityMode.INDEX -> identityIndex == null
            IdentityMode.NOTHING -> true
        }
}

/**
 * A source table's replica identity and the keys it could have. This is the input of ADR 0014's
 * rule: a table published for UPDATE or DELETE needs an identity, its primary key or a unique
 * index over NOT NULL columns, and that identity is also its merge key in tables.yaml.
 */
data class RelationIdentity(
    val relation: String,
    val kind: String,
    val mode: IdentityMode,
    val columns: List<String>,
    val uniqueIndexes: List<KeyIndex>,
    /** For a partitioned table, its leaf partitions; empty otherwise. */
    val leaves: List<LeafIdentity>,
    /** For a partition, the partitioned table at the top of its tree. */
    val partitionRoot: String?,
) {
    val primaryKey: KeyIndex? get() = uniqueIndexes.firstOrNull { it.primary }

    val identityIndex: KeyIndex? get() = uniqueIndexes.firstOrNull { it.isIdentity }

    val partitioned: Boolean get() = kind == "partitioned table"

    /**
     * The columns an UPDATE or DELETE carries for the old row (pgoutput's old key), or null when
     * it carries none and the source therefore refuses UPDATE and DELETE once the table is
     * published for them. FULL carries every column.
     */
    val oldKeyColumns: List<String>?
        get() = when (mode) {
            IdentityMode.DEFAULT -> primaryKey?.columns
            IdentityMode.INDEX -> identityIndex?.columns
            IdentityMode.FULL -> columns
            IdentityMode.NOTHING -> null
        }

    /** True when Postgres refuses this table's UPDATE and DELETE while a publication that publishes them includes it. */
    val refusesUpdates: Boolean
        get() = if (partitioned) leaves.any { it.refusesUpdates } else oldKeyColumns == null

    /** Leaves whose own identity refuses UPDATE and DELETE (the leaves are what Postgres checks). */
    val refusingLeaves: List<LeafIdentity> get() = leaves.filter { it.refusesUpdates }

    /** Unique indexes Postgres would accept as an identity, primary key first. */
    val eligibleKeys: List<KeyIndex> get() = uniqueIndexes.filter { it.eligible }.sortedWith(compareBy({ !it.primary }, { it.name }))

    /** One phrase: `default (primary key invoices_pkey: id)`, `index x_uk (a, b)`, `full`, `nothing`, `default, no primary key`. */
    fun describe(): String = when (mode) {
        IdentityMode.DEFAULT -> primaryKey?.let { "default (primary key ${it.name}: ${it.columns.joinToString(", ")})" } ?: "default, no primary key"
        IdentityMode.INDEX -> identityIndex?.let { "index ${it.describe()}" } ?: "index (none marked)"
        IdentityMode.FULL -> "full"
        IdentityMode.NOTHING -> "nothing"
    }

    /**
     * True when [key] (tables.yaml) names the same columns as the identity, in any order. Under
     * FULL the old row carries every column, so any key of existing columns is carried.
     */
    fun keyMatches(key: List<String>): Boolean {
        if (mode == IdentityMode.FULL) return key.isNotEmpty() && key.all { it in columns }
        val identity = oldKeyColumns ?: return false
        return identity.toSet() == key.toSet()
    }
}

/** Reads replica identities from the catalogs; a relation that does not exist reads as null. */
object IdentityReader {
    fun read(c: Connection, relation: String): RelationIdentity? {
        val rel = c.rows(
            "SELECT c.oid::text AS oid, c.relkind::text AS kind, c.relreplident::text AS ident, " +
                "CASE WHEN c.relispartition THEN (SELECT rn.nspname || '.' || rc.relname FROM pg_class rc " +
                "JOIN pg_namespace rn ON rn.oid = rc.relnamespace WHERE rc.oid = pg_partition_root(c.oid)) END AS root " +
                "FROM pg_class c WHERE c.oid = to_regclass(?)", relation,
        ).firstOrNull() ?: return null
        val oid = rel["oid"]!!.toLong()
        val columns = c.rows(
            "SELECT attname FROM pg_attribute WHERE attrelid = ? AND attnum > 0 AND NOT attisdropped ORDER BY attnum", oid,
        ).map { it["attname"]!! }
        val kind = RelationKinds.label(rel["kind"]!!)
        return RelationIdentity(
            relation = relation,
            kind = kind,
            mode = IdentityMode.of(rel["ident"]!!),
            columns = columns,
            uniqueIndexes = uniqueIndexes(c, oid),
            leaves = if (kind == "partitioned table") leaves(c, oid) else emptyList(),
            partitionRoot = rel["root"],
        )
    }

    fun uniqueIndexes(c: Connection, oid: Long): List<KeyIndex> = c.rows(
        "SELECT i.relname AS name, x.indisprimary::text AS pk, x.indisvalid::text AS valid, x.indimmediate::text AS immediate, " +
            "(x.indpred IS NOT NULL)::text AS partial, (x.indexprs IS NOT NULL)::text AS exprs, x.indisreplident::text AS ident, " +
            "(SELECT string_agg(a.attname, ',' ORDER BY k.ord) FROM unnest(x.indkey) WITH ORDINALITY k(attnum, ord) " +
            " JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = k.attnum WHERE k.ord <= x.indnkeyatts) AS cols, " +
            "coalesce((SELECT bool_and(a.attnotnull) FROM unnest(x.indkey) WITH ORDINALITY k(attnum, ord) " +
            " JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = k.attnum WHERE k.ord <= x.indnkeyatts), false)::text AS notnull " +
            "FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE x.indrelid = ? AND x.indisunique ORDER BY 1", oid,
    ).map {
        KeyIndex(
            name = it["name"]!!,
            primary = it["pk"] == "true",
            valid = it["valid"] == "true",
            immediate = it["immediate"] == "true",
            partial = it["partial"] == "true",
            expressions = it["exprs"] == "true",
            columns = (it["cols"] ?: "").split(',').filter { s -> s.isNotEmpty() },
            allNotNull = it["notnull"] == "true",
            isIdentity = it["ident"] == "true",
        )
    }

    fun leaves(c: Connection, oid: Long): List<LeafIdentity> = c.rows(
        "SELECT n.nspname || '.' || c.relname AS rel, c.relreplident::text AS ident, " +
            "EXISTS (SELECT 1 FROM pg_index x WHERE x.indrelid = c.oid AND x.indisprimary)::text AS pk, " +
            "(SELECT i.relname FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE x.indrelid = c.oid AND x.indisreplident) AS identidx " +
            "FROM pg_partition_tree(?::oid::regclass) pt JOIN pg_class c ON c.oid = pt.relid JOIN pg_namespace n ON n.oid = c.relnamespace " +
            "WHERE pt.isleaf ORDER BY 1", oid,
    ).map { LeafIdentity(it["rel"]!!, IdentityMode.of(it["ident"]!!), it["pk"] == "true", it["identidx"]) }

    /** Every ordinary and partitioned table of [schema] (partitions left out: they appear under their table). */
    fun tablesOf(c: Connection, schema: String): List<String> = c.rows(
        "SELECT n.nspname || '.' || c.relname AS rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace " +
            "WHERE n.nspname = ? AND c.relkind IN ('r', 'p') AND NOT c.relispartition ORDER BY 1", schema,
    ).map { it["rel"]!! }
}
