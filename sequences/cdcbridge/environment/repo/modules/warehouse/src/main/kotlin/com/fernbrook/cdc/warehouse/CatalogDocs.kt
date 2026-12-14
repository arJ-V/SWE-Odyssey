package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.policy.PolicyException
import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import java.nio.file.Files
import java.nio.file.Path

/**
 * The prose of `docs/warehouse/catalog.yaml` (ADR 0001), for the tools that print a table or a
 * column next to what it means: owner, description, each column's meaning and the `personal`
 * list. `policy.WarehouseCatalog` reads the same file for the policy checks (names and tags
 * only); this reads the words.
 *
 * The catalog documents a mart as a whole (`columns: {}` is allowed for views, whose columns are
 * their SQL's), so a mart's column has no meaning here and the tools say so rather than invent one.
 */
class CatalogDocs(private val tables: Map<String, Entry>) {
    data class Entry(
        val name: String,
        val owner: String?,
        val description: String?,
        val columns: Map<String, String>,
        val personal: Set<String>,
    ) {
        fun meaning(column: String): String? = columns[column]
    }

    fun table(qualifiedName: String): Entry? = tables[qualifiedName]

    val names: Set<String> get() = tables.keys

    /** Tables of [schema], in the catalog's order. */
    fun inSchema(schema: String): List<Entry> = tables.values.filter { it.name.substringBefore('.') == schema }

    /**
     * Columns of a warehouse table the catalog does not document. `cdc-gate` G5 fails a change
     * that leaves one; this is the same comparison for a warehouse that is already built (a
     * production copy, a rehearsal), where the gate does not look. Views are not checked.
     */
    fun undocumented(qualifiedName: String, columns: Collection<String>): List<String> {
        val entry = tables[qualifiedName] ?: return columns.toList()
        if (qualifiedName.startsWith("marts.")) return emptyList()
        return columns.filter { it !in entry.columns }
    }

    companion object {
        const val PATH = "docs/warehouse/catalog.yaml"

        /** The catalog of the tree at [root], or an empty one when the tree has none (an image's build stage). */
        fun load(root: Path): CatalogDocs {
            val path = root.resolve(PATH)
            if (!Files.isRegularFile(path)) return CatalogDocs(emptyMap())
            return parse(YamlDocs.load(path), PATH)
        }

        @Suppress("UNCHECKED_CAST")
        fun parse(doc: Map<String, Any?>, where: String = PATH): CatalogDocs {
            val tables = doc["tables"] as? Map<String, Any?> ?: throw PolicyException("$where: no 'tables' mapping")
            val entries = LinkedHashMap<String, Entry>()
            for ((name, raw) in tables) {
                val view = YamlView("$where#$name", raw as? Map<String, Any?> ?: emptyMap())
                val columns = view.map("columns").mapValues { (_, v) -> v?.toString() ?: "" }
                entries[name] = Entry(name, view.stringOrNull("owner"), view.stringOrNull("description"), columns, view.strings("personal").toSet())
            }
            return CatalogDocs(entries)
        }

        fun parse(text: String, where: String = PATH): CatalogDocs {
            @Suppress("UNCHECKED_CAST")
            val doc = YamlDocs.parse(text) as? Map<String, Any?> ?: throw PolicyException("$where: not a mapping")
            return parse(doc, where)
        }
    }
}
