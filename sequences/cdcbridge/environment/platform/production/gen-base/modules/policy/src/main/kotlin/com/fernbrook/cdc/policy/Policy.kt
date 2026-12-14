package com.fernbrook.cdc.policy

/** What happens to one source column on its way into the warehouse. */
sealed interface Decision {
    data object Allow : Decision
    data class Hash(val kind: String) : Decision
    data object Redact : Decision
    data object Exclude : Decision
}

/** The policy of one table, resolved: default-deny for every column it does not decide. */
class TablePolicy(val name: String, val entry: TableEntry) {
    val source: String get() = entry.source
    val key: List<String> get() = entry.key

    fun decide(column: String): Decision = when {
        column in entry.columns.allow -> Decision.Allow
        column in entry.columns.hash -> Decision.Hash(entry.columns.hash.getValue(column))
        column in entry.columns.exclude -> Decision.Exclude
        else -> Decision.Redact
    }

    /** True when the entry names the column under some decision (default-deny applies otherwise). */
    fun decides(column: String): Boolean =
        column in entry.columns.allow || column in entry.columns.hash ||
            column in entry.columns.redact || column in entry.columns.exclude

    /** The columns `raw.<table>` keeps, in policy order. */
    val warehouseColumns: List<String>
        get() = (entry.columns.allow + entry.columns.hash.keys + entry.columns.redact).distinct()
}

class Policy(val file: TablesFile) {
    val publication: String get() = file.publication
    val tables: Map<String, TablePolicy> = file.tables.mapValues { (name, e) -> TablePolicy(name, e) }

    /** The table whose source is [qualifiedSource] (`app.invoices`), or null. */
    fun forSource(qualifiedSource: String): TablePolicy? = tables.values.firstOrNull { it.source == qualifiedSource }

    fun table(name: String): TablePolicy =
        tables[name] ?: throw PolicyException("no table '$name' in tables.yaml")

    fun validate() {
        for ((name, t) in tables) {
            if (!Regex("[a-z][a-z0-9_]*").matches(name)) throw PolicyException("tables.yaml#$name: not a table name")
            if (t.key.isEmpty()) throw PolicyException("tables.yaml#$name: no key")
            if (!t.source.contains('.')) throw PolicyException("tables.yaml#$name: source must be schema-qualified")
            val c = t.entry.columns
            val all = c.allow + c.hash.keys + c.redact + c.exclude
            val twice = all.groupingBy { it }.eachCount().filterValues { it > 1 }.keys
            if (twice.isNotEmpty()) throw PolicyException("tables.yaml#$name: columns decided twice: ${twice.sorted()}")
            for (k in t.key) {
                if (t.decide(k) != Decision.Allow) throw PolicyException("tables.yaml#$name: key column $k must be allowed")
            }
            for (kind in c.hash.values) {
                if (kind !in MaskKinds.ALL) throw PolicyException("tables.yaml#$name: unknown mask kind '$kind'")
            }
        }
    }
}

object MaskKinds {
    const val EMAIL = "email"
    const val PHONE = "phone"
    const val NAME = "name"
    const val TEXT = "text"
    val ALL = setOf(EMAIL, PHONE, NAME, TEXT)
}
