package com.fernbrook.cdc.marts

/**
 * What a piece of warehouse SQL reads: the schema-qualified relations it names (`raw.x`,
 * `hist.x_changes`, `marts.x`, `dump.x`, `meta.x`), found in its code with comments and string
 * literals taken out, so a comment that names a table is not a read and neither is a literal like
 * `'raw.invoices'`. Aliased columns (`p.amount`) are not relations: only the five warehouse
 * schemas count.
 *
 * It is a reader of the text, not a parser: a relation named only through dynamic SQL is not
 * found. Marts and exports are plain SQL, so it finds every read they make.
 */
object SqlRelations {
    val SCHEMAS = listOf("raw", "hist", "marts", "dump", "meta")

    private val QUALIFIED = Regex("""(?<![A-Za-z0-9_."])(raw|hist|marts|dump|meta)\.([A-Za-z_][A-Za-z0-9_]*)""", RegexOption.IGNORE_CASE)
    private val CREATES = Regex("""create\s+(?:or\s+replace\s+)?(?:view|table)\s+(?:if\s+not\s+exists\s+)?([a-z_]+\.[a-z0-9_]+)""", RegexOption.IGNORE_CASE)

    /** The SQL with `--` and block comments removed and every string literal emptied (`''`). */
    fun code(sql: String): String {
        val out = StringBuilder(sql.length)
        var i = 0
        while (i < sql.length) {
            val c = sql[i]
            when {
                c == '-' && sql.startsWith("--", i) -> {
                    while (i < sql.length && sql[i] != '\n') i++
                    continue
                }
                c == '/' && sql.startsWith("/*", i) -> {
                    val end = sql.indexOf("*/", i + 2)
                    i = if (end < 0) sql.length else end + 2
                    out.append(' ')
                    continue
                }
                c == '\'' -> {
                    // a literal ends at the next quote not doubled ('it''s')
                    var j = i + 1
                    while (j < sql.length) {
                        if (sql[j] == '\'') {
                            if (j + 1 < sql.length && sql[j + 1] == '\'') { j += 2; continue }
                            break
                        }
                        j++
                    }
                    out.append("''")
                    i = j + 1
                    continue
                }
                else -> out.append(c)
            }
            i++
        }
        return out.toString()
    }

    /** The relations the statement creates (`CREATE [OR REPLACE] VIEW|TABLE s.n`), lower case. */
    fun creates(sql: String): Set<String> =
        CREATES.findAll(code(sql)).map { it.groupValues[1].lowercase() }.toSortedSet()

    /** Every relation the SQL reads, lower case and sorted; what it creates is not a read. */
    fun reads(sql: String): Set<String> {
        val text = code(sql)
        val created = creates(sql)
        return QUALIFIED.findAll(text)
            .map { "${it.groupValues[1]}.${it.groupValues[2]}".lowercase() }
            .filter { it !in created }
            .toSortedSet()
    }

    /** Whether the SQL's code (not its comments) uses [word] as a whole identifier. */
    fun mentions(sql: String, word: String): Boolean =
        Regex("""(?<![A-Za-z0-9_])${Regex.escape(word)}(?![A-Za-z0-9_])""", RegexOption.IGNORE_CASE).containsMatchIn(code(sql))
}

/** One mart as the graph sees it: its place in `index.txt` and the relations its SQL reads. */
data class MartNode(val name: String, val position: Int, val sql: String, val reads: Set<String>, val creates: Set<String>) {
    val relation: String get() = "marts.$name"
    val martInputs: List<String> get() = reads.filter { it.startsWith("marts.") }.map { it.removePrefix("marts.") }
    val baseInputs: List<String> get() = reads.filterNot { it.startsWith("marts.") }
}

/** A consumer of a relation: a mart that reads it, directly or through other marts (`via`). */
data class MartConsumer(val mart: String, val direct: Boolean, val via: List<String>)

/**
 * The marts' dependency graph, from `index.txt` and each mart's SQL. Three uses:
 *
 * - **Order.** `MartBuilder` creates the views in index order, and a view must be created after
 *   the views it reads, so `problems()` reports a mart that reads one listed after it or not
 *   listed at all. DuckDB would only fail at the first query of the view; this fails the test.
 * - **Conventions.** Marts read `raw`, `hist` and other marts, never `meta` (docs/conventions.md),
 *   and each file creates the view its index entry names.
 * - **Consumers.** A change to a raw table or column must keep every mart that reads it whole
 *   (runbook add-a-mart.md, "Changing what a mart reads"). `consumers()` lists them, including
 *   marts that read it only through another mart.
 */
class MartGraph(val nodes: List<MartNode>) {
    private val byName = nodes.associateBy { it.name }

    fun node(name: String): MartNode? = byName[name.removePrefix("marts.")]

    /** One line per problem, `marts/<name>.sql: <what>`; empty when the index builds. */
    fun problems(): List<String> {
        val out = ArrayList<String>()
        val seen = HashSet<String>()
        for (n in nodes) {
            if (!seen.add(n.name)) out += "marts/index.txt: ${n.name} is listed twice"
            if (n.relation !in n.creates) {
                val made = if (n.creates.isEmpty()) "creates no view" else "creates ${n.creates.joinToString()}"
                out += "marts/${n.name}.sql: $made, not ${n.relation}"
            }
            for (input in n.martInputs) {
                val target = byName[input]
                when {
                    target == null -> out += "marts/${n.name}.sql: reads marts.$input, which index.txt does not list"
                    target.position >= n.position && input != n.name ->
                        out += "marts/${n.name}.sql: reads marts.$input, which index.txt builds after it (line ${target.position + 1})"
                }
            }
            for (r in n.reads.filter { it.startsWith("meta.") }) {
                out += "marts/${n.name}.sql: reads $r (marts read raw, hist and other marts, never meta)"
            }
        }
        return out
    }

    /** Marts that read [relation] directly, and, when [column] is given, whose code names it. */
    fun readers(relation: String, column: String? = null): List<MartNode> {
        val rel = relation.lowercase()
        return nodes.filter { rel in it.reads && (column == null || SqlRelations.mentions(it.sql, column)) }
    }

    /**
     * Every mart that depends on [relation]: the direct readers (filtered by [column] when given),
     * then, transitively, every mart that reads one of them. `via` is the chain of marts between.
     */
    fun consumers(relation: String, column: String? = null): List<MartConsumer> {
        val out = LinkedHashMap<String, MartConsumer>()
        val queue = ArrayDeque<MartConsumer>()
        for (n in readers(relation, column)) {
            val c = MartConsumer(n.name, true, emptyList())
            out[n.name] = c
            queue += c
        }
        while (queue.isNotEmpty()) {
            val c = queue.removeFirst()
            for (n in readers("marts.${c.mart}")) {
                if (n.name in out) continue
                val next = MartConsumer(n.name, false, c.via + c.mart)
                out[n.name] = next
                queue += next
            }
        }
        return out.values.sortedBy { byName[it.mart]?.position ?: Int.MAX_VALUE }
    }

    /** Every base relation (raw, hist, dump) [mart] reads, directly or through the marts it reads. */
    fun upstream(mart: String): Set<String> {
        val out = sortedSetOf<String>()
        val seen = HashSet<String>()
        fun walk(name: String) {
            val n = byName[name] ?: return
            if (!seen.add(name)) return
            out += n.baseInputs
            n.martInputs.forEach { walk(it) }
        }
        walk(mart.removePrefix("marts."))
        return out
    }

    companion object {
        fun of(marts: List<Mart>): MartGraph = MartGraph(marts.mapIndexed { i, m ->
            MartNode(m.name, i, m.sql, SqlRelations.reads(m.sql), SqlRelations.creates(m.sql))
        })

        /** The graph of the marts this build ships. */
        fun load(): MartGraph = of(MartBuilder.marts())
    }
}

/** Text for `cdcctl marts deps` and `cdcctl marts consumers` (the CLI's wiring is in modules/cli). */
object MartGraphText {
    fun deps(graph: MartGraph): String = buildString {
        val width = graph.nodes.maxOfOrNull { it.name.length } ?: 0
        for (n in graph.nodes) {
            append(n.name.padEnd(width)).append("  <- ")
            append(if (n.reads.isEmpty()) "(nothing)" else n.reads.joinToString(", "))
            append('\n')
        }
        val problems = graph.problems()
        if (problems.isEmpty()) append("${graph.nodes.size} mart(s), build order ok\n")
        else problems.forEach { append("PROBLEM ").append(it).append('\n') }
    }

    fun consumers(graph: MartGraph, relation: String, column: String?): String = buildString {
        val list = graph.consumers(relation, column)
        val what = if (column == null) relation else "$relation.$column"
        if (list.isEmpty()) {
            append("no mart reads $what\n")
            return@buildString
        }
        for (c in list) {
            append(c.mart)
            if (c.direct) append("  (reads it)") else append("  (through ${c.via.joinToString(" -> ")})")
            append('\n')
        }
        if (column != null) {
            append("direct readers are marts whose SQL reads $relation and names $column; ")
            append("check the marts read through them by hand\n")
        }
    }
}
