package com.fernbrook.cdc.source

/**
 * What `cdcctl source describe` shows of a relation, plus what `--json` adds for scripts: the
 * identity as ADR 0014 reads it (the old key an UPDATE or DELETE carries, the unique keys that
 * could serve) and the publications that carry the relation, directly or through its partitions.
 */
data class RelationDescription(
    val info: RelationInfo,
    /** Null for views and other relations without a replica identity. */
    val identity: RelationIdentity?,
    val publications: List<String>,
)

class SourceDescriber(private val source: Source) {
    fun describe(relation: String): RelationDescription {
        val info = SourceInspector(source).describe(relation)
        return source.use { c ->
            val identity = if (info.kind == "table" || info.kind == "partitioned table") IdentityReader.read(c, relation) else null
            val publications = c.rows(
                "SELECT DISTINCT pt.pubname FROM pg_publication_tables pt " +
                    "JOIN pg_namespace n ON n.nspname = pt.schemaname JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = pt.tablename " +
                    "WHERE c.oid = to_regclass(?) OR (c.relispartition AND pg_partition_root(c.oid) = to_regclass(?)) ORDER BY 1",
                relation, relation,
            ).map { it["pubname"]!! }
            RelationDescription(info, identity, publications)
        }
    }
}

/** `cdcctl source describe --json`. Keys in a fixed order; the text form stays the command's default. */
object RelationJson {
    fun render(d: RelationDescription): String = PrettyJson.write(document(d))

    fun document(d: RelationDescription): Map<String, Any?> {
        val r = d.info
        val id = d.identity
        return linkedMapOf(
            "relation" to r.qualifiedName,
            "kind" to r.kind,
            "estimated_rows" to r.rows,
            "replica_identity" to r.replicaIdentity,
            "identity_index" to r.identityIndex,
            "primary_key" to r.primaryKey,
            "columns" to r.columns.map { c ->
                linkedMapOf(
                    "name" to c.name,
                    "type" to c.type,
                    "type_oid" to c.typeOid,
                    "typmod" to c.typmod,
                    "not_null" to c.notNull,
                    "default" to c.default,
                )
            },
            "indexes" to r.indexes.map { i ->
                linkedMapOf(
                    "name" to i.name,
                    "unique" to i.unique,
                    "primary" to i.primary,
                    "columns" to i.columns,
                    "definition" to i.definition,
                )
            },
            "partitions" to r.partitions,
            "publications" to d.publications,
            "identity" to id?.let {
                linkedMapOf(
                    "old_key_columns" to it.oldKeyColumns,
                    "refuses_update_and_delete" to it.refusesUpdates,
                    "eligible_keys" to it.eligibleKeys.map { k -> linkedMapOf("index" to k.name, "columns" to k.columns, "primary" to k.primary) },
                    "ineligible_unique_indexes" to it.uniqueIndexes.filter { k -> !k.eligible }
                        .map { k -> linkedMapOf("index" to k.name, "columns" to k.columns, "why" to k.refusals()) },
                    "partitions_without_identity" to it.refusingLeaves.map { l -> l.relation }.takeIf { _ -> it.partitioned },
                    "partition_root" to it.partitionRoot,
                )
            },
            "view_definition" to r.viewDefinition,
        )
    }
}
