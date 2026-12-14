package com.fernbrook.cdc.dq

import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import com.fernbrook.cdc.warehouse.Warehouse

/**
 * What a rule is about, beyond its SQL: the team that answers for a failure (`owner:`) and the
 * relation it checks (`table:`; `hist` for a rule over every history table). Both are optional in
 * a rule file; rules written before they existed report as `unassigned`.
 */
data class RuleInfo(val name: String, val owner: String?, val table: String?, val severity: String, val description: String)

object RuleCatalog {
    const val UNASSIGNED = "unassigned"

    fun all(): List<RuleInfo> = DataQuality.rules().map { info(it) }

    fun info(rule: Rule): RuleInfo {
        val text = resource("dq/${rule.name}.yaml") ?: error("dq/${rule.name}.yaml missing")
        @Suppress("UNCHECKED_CAST")
        val v = YamlView("dq/${rule.name}.yaml", YamlDocs.parse(text) as Map<String, Any?>)
        return RuleInfo(rule.name, v.stringOrNull("owner"), v.stringOrNull("table"), rule.severity, rule.description)
    }

    /** Rules whose `table:` is [relation] (or, for a `hist.*` relation, the rules over all of `hist`). */
    fun on(relation: String): List<RuleInfo> {
        val rel = relation.lowercase()
        return all().filter { it.table == rel || (it.table == "hist" && rel.startsWith("hist.")) }
    }

    private fun resource(path: String): String? =
        RuleCatalog::class.java.classLoader.getResourceAsStream(path)?.use { it.readBytes().toString(Charsets.UTF_8) }
}

/**
 * The `dq run` report grouped by owning team, for the morning mail each team gets: per team its
 * failures first (errors, then warnings), then a count of the rules that passed. [sample] gives
 * the first violating rows of one rule, so the reader can start from a key instead of the count.
 */
object RuleReport {
    enum class State { OK, WARN, FAIL, ERROR }

    fun state(r: RuleResult): State = when {
        r.error != null -> State.ERROR
        r.violations == 0L -> State.OK
        r.rule.severity == "warn" -> State.WARN
        else -> State.FAIL
    }

    fun render(results: List<RuleResult>, info: Map<String, RuleInfo>): String = buildString {
        val byOwner = results.groupBy { info[it.rule.name]?.owner ?: RuleCatalog.UNASSIGNED }.toSortedMap()
        for ((owner, rs) in byOwner) {
            append(owner).append('\n')
            val shown = rs.filter { state(it) != State.OK }
                .sortedWith(compareBy({ order(state(it)) }, { it.rule.name }))
            for (r in shown) {
                append("  ").append(state(r).name.padEnd(5)).append(' ').append(r.rule.name)
                when (state(r)) {
                    State.ERROR -> append(": ").append(r.error)
                    else -> append(": ").append(r.violations).append(" row(s)")
                }
                info[r.rule.name]?.table?.let { append("  [").append(it).append(']') }
                append('\n')
            }
            val ok = rs.count { state(it) == State.OK }
            append("  ").append(ok).append(" of ").append(rs.size).append(" rule(s) passed\n")
        }
        append(summary(results)).append('\n')
    }

    fun summary(results: List<RuleResult>): String {
        val counts = results.groupingBy { state(it) }.eachCount()
        return "dq: ${results.size} rule(s): ${counts[State.OK] ?: 0} ok, ${counts[State.WARN] ?: 0} warned, " +
            "${counts[State.FAIL] ?: 0} failed, ${counts[State.ERROR] ?: 0} error(s)"
    }

    /** Tab-separated, one line per rule (`rule owner table severity state violations`), for scripts. */
    fun tsv(results: List<RuleResult>, info: Map<String, RuleInfo>): String = buildString {
        append("rule\towner\ttable\tseverity\tstate\tviolations\n")
        for (r in results.sortedBy { it.rule.name }) {
            val i = info[r.rule.name]
            append(r.rule.name).append('\t').append(i?.owner ?: RuleCatalog.UNASSIGNED).append('\t')
            append(i?.table ?: "").append('\t').append(r.rule.severity).append('\t')
            append(state(r).name.lowercase()).append('\t').append(if (r.error != null) "" else r.violations.toString()).append('\n')
        }
    }

    /** The first [limit] rows [rule]'s SQL returns, in the order it returns them. */
    fun sample(warehouse: Warehouse, rule: Rule, limit: Int = 5): List<Map<String, Any?>> {
        require(limit > 0) { "limit must be positive" }
        return warehouse.rows("SELECT * FROM (${rule.sql.trim().removeSuffix(";")}) violations LIMIT $limit")
    }

    private fun order(s: State) = when (s) {
        State.ERROR -> 0
        State.FAIL -> 1
        State.WARN -> 2
        State.OK -> 3
    }
}
