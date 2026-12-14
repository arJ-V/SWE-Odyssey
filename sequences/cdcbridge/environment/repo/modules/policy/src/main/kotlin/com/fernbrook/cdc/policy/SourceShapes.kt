package com.fernbrook.cdc.policy

import java.nio.file.Files
import java.nio.file.Path

/** A source column as the catalog describes it: name, type (OID, modifier, `format_type` text), nullability. */
data class SourceColumnShape(val name: String, val typeOid: Int, val typmod: Int, val type: String, val notNull: Boolean)

/** A unique index of a source relation (the primary key is one), by its columns in index order. */
data class UniqueKeyShape(val name: String, val primary: Boolean, val columns: List<String>)

/**
 * What the policy needs to know about a source relation: its kind (`table`, `partitioned table`,
 * `view`, ...), its columns in order, and its unique keys. Nothing about rows, publications or
 * replica identity: the policy decides columns, and those are the source module's reports.
 */
data class SourceRelationShape(
    val qualifiedName: String,
    val kind: String,
    val columns: List<SourceColumnShape>,
    val uniqueKeys: List<UniqueKeyShape>,
) {
    fun column(name: String): SourceColumnShape? = columns.firstOrNull { it.name == name }
}

/**
 * Source relations by qualified name, for checks that compare the policy with the source. The CLI
 * adapts the source inspector to it; tests give fixed shapes. [relation] returns null for a
 * relation the source does not have.
 */
fun interface SourceShapes {
    fun relation(qualifiedName: String): SourceRelationShape?

    companion object {
        fun of(vararg relations: SourceRelationShape): SourceShapes {
            val map = relations.associateBy { it.qualifiedName }
            return SourceShapes { map[it] }
        }
    }
}

/**
 * The parts of `docs/warehouse/catalog.yaml` (ADR 0001) the policy checks against: each warehouse
 * table's owner, its documented columns and its `personal` list.
 */
class WarehouseCatalog(private val tables: Map<String, Table>) {
    data class Table(val owner: String?, val columns: Set<String>, val personal: Set<String>)

    fun table(qualifiedName: String): Table? = tables[qualifiedName]

    /** The catalog's entry for the `raw` table a tables.yaml entry feeds. */
    fun raw(policyTable: String): Table? = tables["raw.$policyTable"]

    val names: Set<String> get() = tables.keys

    companion object {
        fun load(root: Path): WarehouseCatalog? {
            val path = root.resolve("docs/warehouse/catalog.yaml")
            if (!Files.isRegularFile(path)) return null
            return parse(YamlDocs.load(path), path.toString())
        }

        @Suppress("UNCHECKED_CAST")
        fun parse(doc: Map<String, Any?>, where: String = "catalog.yaml"): WarehouseCatalog {
            val tables = doc["tables"] as? Map<String, Any?> ?: throw PolicyException("$where: no 'tables' mapping")
            return WarehouseCatalog(tables.mapValues { (name, v) ->
                val view = YamlView("$where#$name", v as? Map<String, Any?> ?: emptyMap())
                Table(view.stringOrNull("owner"), view.map("columns").keys, view.strings("personal").toSet())
            })
        }
    }
}
