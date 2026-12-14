package com.fernbrook.cdc.policy

import com.charleskorn.kaml.Yaml
import com.charleskorn.kaml.YamlConfiguration
import kotlinx.serialization.Serializable
import java.nio.file.Files
import java.nio.file.Path

/**
 * `tables.yaml`, the table policy (ADR 0004). One entry per replicated table: where it comes
 * from, its merge key, and a decision for each source column. Unknown keys are errors.
 */
@Serializable
data class TablesFile(
    val version: Int,
    val publication: String,
    val tables: Map<String, TableEntry>,
)

@Serializable
data class TableEntry(
    /** The source relation, schema-qualified (`app.invoices`). */
    val source: String,
    /** The merge key: the source's primary key, or the unique index the table is identified by. */
    val key: List<String>,
    val columns: ColumnDecisions = ColumnDecisions(),
    /** Who answers questions about the table's data (docs/warehouse/catalog.yaml repeats it). */
    val owner: String? = null,
)

/**
 * allow: copied in the clear. hash: keyed hash (ADR 0005), value is the mask kind (email, phone,
 * name, text). redact: kept as a column, always NULL. exclude: not kept at all.
 */
@Serializable
data class ColumnDecisions(
    val allow: List<String> = emptyList(),
    val hash: Map<String, String> = emptyMap(),
    val redact: List<String> = emptyList(),
    val exclude: List<String> = emptyList(),
)

object TablesLoader {
    private val yaml = Yaml(configuration = YamlConfiguration(strictMode = true))

    fun loadFile(path: Path): Policy {
        val text = Files.readString(path)
        val file = try {
            yaml.decodeFromString(TablesFile.serializer(), text)
        } catch (e: Exception) {
            throw PolicyException("$path: ${e.message}")
        }
        return Policy(file).also { it.validate() }
    }

    /** `tables.yaml` at the repository root. */
    fun load(root: Path): Policy = loadFile(root.resolve("tables.yaml"))
}

class PolicyException(message: String) : RuntimeException(message)
