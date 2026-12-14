package com.fernbrook.cdc.dq

import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import com.fernbrook.cdc.warehouse.Warehouse

data class Rule(val name: String, val description: String, val sql: String, val severity: String)

data class RuleResult(val rule: Rule, val violations: Long, val error: String?) {
    val passed: Boolean get() = error == null && (violations == 0L || rule.severity == "warn")
}

/**
 * Data-quality rules (`resources/dq/<rule>.yaml`): each `sql` returns the violating rows; a rule
 * passes when it returns none. `severity: warn` rules report without failing.
 */
object DataQuality {
    fun rules(): List<Rule> {
        val index = resource("dq/index.txt") ?: return emptyList()
        return index.lines().map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") }.map { name ->
            @Suppress("UNCHECKED_CAST")
            val v = YamlView("dq/$name.yaml", YamlDocs.parse(resource("dq/$name.yaml") ?: error("dq/$name.yaml missing")) as Map<String, Any?>)
            Rule(name, v.stringOrNull("description") ?: "", v.string("sql"), v.stringOrNull("severity") ?: "error")
        }
    }

    fun run(warehouse: Warehouse, only: String? = null): List<RuleResult> =
        rules().filter { only == null || it.name == only }.map { rule ->
            try {
                val n = (warehouse.scalar("SELECT count(*) FROM (${rule.sql}) violations") as Number).toLong()
                RuleResult(rule, n, null)
            } catch (e: Exception) {
                RuleResult(rule, -1, e.message?.lineSequence()?.first())
            }
        }

    private fun resource(path: String): String? =
        DataQuality::class.java.classLoader.getResourceAsStream(path)?.use { it.readBytes().toString(Charsets.UTF_8) }
}
