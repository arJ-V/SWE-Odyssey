package com.fernbrook.cdc.policy

import com.charleskorn.kaml.Yaml
import com.charleskorn.kaml.YamlList
import com.charleskorn.kaml.YamlMap
import com.charleskorn.kaml.YamlNode
import com.charleskorn.kaml.YamlNull
import com.charleskorn.kaml.YamlScalar
import com.charleskorn.kaml.YamlTaggedNode
import java.nio.file.Files
import java.nio.file.Path

/** Untyped YAML (ops steps, export and dq definitions, schedules) as maps, lists and strings. */
object YamlDocs {
    fun parse(text: String): Any? = convert(Yaml.default.parseToYamlNode(text))

    @Suppress("UNCHECKED_CAST")
    fun load(path: Path): Map<String, Any?> {
        val value = try {
            parse(Files.readString(path))
        } catch (e: Exception) {
            throw PolicyException("$path: ${e.message}")
        }
        return value as? Map<String, Any?> ?: throw PolicyException("$path: expected a mapping at the top level")
    }

    private fun convert(node: YamlNode): Any? = when (node) {
        is YamlNull -> null
        is YamlScalar -> node.content
        is YamlList -> node.items.map { convert(it) }
        is YamlMap -> node.entries.entries.associate { (k, v) -> k.content to convert(v) }
        is YamlTaggedNode -> convert(node.innerNode)
    }
}

/** Typed reads from a [YamlDocs] mapping, with the file named in errors. */
class YamlView(private val where: String, private val map: Map<String, Any?>) {
    fun string(key: String): String = map[key] as? String ?: throw PolicyException("$where: '$key' is required")
    fun stringOrNull(key: String): String? = map[key] as? String
    fun int(key: String): Int = string(key).toIntOrNull() ?: throw PolicyException("$where: '$key' must be a number")

    @Suppress("UNCHECKED_CAST")
    fun strings(key: String): List<String> = (map[key] as? List<Any?>)?.map { it.toString() } ?: emptyList()

    @Suppress("UNCHECKED_CAST")
    fun map(key: String): Map<String, Any?> = map[key] as? Map<String, Any?> ?: emptyMap()

    fun has(key: String): Boolean = key in map
    val keys: Set<String> get() = map.keys
    val raw: Map<String, Any?> get() = map
}
