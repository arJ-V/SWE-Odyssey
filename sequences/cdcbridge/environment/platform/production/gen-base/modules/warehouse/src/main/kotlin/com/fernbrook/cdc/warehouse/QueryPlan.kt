package com.fernbrook.cdc.warehouse

import java.math.BigDecimal

/**
 * One operator of a DuckDB plan. Estimated plans (`EXPLAIN (FORMAT JSON)`) carry [info] only;
 * analyzed plans (`EXPLAIN (ANALYZE, FORMAT JSON)`, which runs the statement) also carry the rows
 * the operator produced, the rows it scanned and its time.
 */
data class PlanNode(
    val name: String,
    val info: Map<String, String>,
    val children: List<PlanNode>,
    val rows: Long? = null,
    val rowsScanned: Long? = null,
    val seconds: Double? = null,
) {
    /** The estimate DuckDB printed for the operator (`Estimated Cardinality`). */
    val estimatedRows: Long? get() = info["Estimated Cardinality"]?.trim()?.toLongOrNull()

    /** For scans, the table (DuckDB prints the bare name). */
    val table: String? get() = info["Text"]?.takeIf { isScan }

    val isScan: Boolean get() = name.endsWith("_SCAN")

    fun walk(): Sequence<PlanNode> = sequence {
        yield(this@PlanNode)
        for (c in children) yieldAll(c.walk())
    }
}

/** A plan and, when it was analyzed, the statement's total time. */
data class QueryPlan(val roots: List<PlanNode>, val analyzed: Boolean, val totalSeconds: Double?) {
    fun nodes(): Sequence<PlanNode> = roots.asSequence().flatMap { it.walk() }

    companion object {
        /** `EXPLAIN (FORMAT JSON)`: an array of operators with `name`, `extra_info`, `children`. */
        fun estimated(json: String): QueryPlan {
            val doc = PlanJson.parse(json)
            val roots = (doc as? List<*>)?.map { node(it, analyzed = false) }
                ?: throw IllegalArgumentException("not an estimated plan: expected an array")
            return QueryPlan(roots, analyzed = false, totalSeconds = null)
        }

        /**
         * `EXPLAIN (ANALYZE, FORMAT JSON)`: a profile object whose children are operators with
         * `operator_type`, `operator_cardinality`, `operator_rows_scanned`, `operator_timing`. The
         * profiler's own `EXPLAIN_ANALYZE` operator is dropped.
         */
        fun analyzed(json: String): QueryPlan {
            val doc = PlanJson.parse(json) as? Map<*, *> ?: throw IllegalArgumentException("not an analyzed plan: expected an object")
            val top = (doc["children"] as? List<*>).orEmpty().map { node(it, analyzed = true) }
            val roots = top.flatMap { if (it.name == "EXPLAIN_ANALYZE") it.children else listOf(it) }
            val total = (doc["latency"] as? Number)?.toDouble()
            return QueryPlan(roots, analyzed = true, totalSeconds = total)
        }

        private fun node(raw: Any?, analyzed: Boolean): PlanNode {
            val m = raw as? Map<*, *> ?: throw IllegalArgumentException("a plan node is not an object")
            val name = ((if (analyzed) m["operator_type"] else m["name"]) as? String)?.trim() ?: "?"
            val info = (m["extra_info"] as? Map<*, *>).orEmpty().entries.associate { (k, v) ->
                k.toString() to when (v) {
                    is List<*> -> v.joinToString(", ")
                    else -> v?.toString() ?: ""
                }
            }
            val children = (m["children"] as? List<*>).orEmpty().map { node(it, analyzed) }
            return if (!analyzed) PlanNode(name, info, children) else PlanNode(
                name, info, children,
                rows = (m["operator_cardinality"] as? Number)?.toLong(),
                rowsScanned = (m["operator_rows_scanned"] as? Number)?.toLong(),
                seconds = (m["operator_timing"] as? Number)?.toDouble(),
            )
        }
    }
}

/**
 * `cdcctl wh explain [--analyze] <sql>`: the plan DuckDB chooses, as an indented tree with each
 * scan's table, filters and row estimate, and a few plain notes on what usually makes a warehouse
 * query slow here (a whole `hist` table read without a filter, a join without an equality
 * condition). `--analyze` runs the statement, so it takes reads only.
 */
class Explainer(private val reader: WarehouseReader) {
    fun explain(sql: String, analyze: Boolean): QueryPlan {
        val kind = SqlText.kind(sql)
        if (analyze && kind != StatementKind.READ) {
            throw IllegalArgumentException("--analyze runs the statement, and this one ${kind.describes}; explain it without --analyze")
        }
        val body = sql.trim().trimEnd(';')
        val prefix = if (analyze) "EXPLAIN (ANALYZE, FORMAT JSON) " else "EXPLAIN (FORMAT JSON) "
        val table = reader.read(prefix + body)
        val json = table.rows.lastOrNull()?.getOrNull(1) ?: throw IllegalStateException("DuckDB returned no plan")
        return if (analyze) QueryPlan.analyzed(json) else QueryPlan.estimated(json)
    }
}

object PlanText {
    /** Scans of more estimated rows than this with no filter get a note. */
    const val LARGE_SCAN_ROWS = 100_000L

    fun render(plan: QueryPlan): String {
        val sb = StringBuilder()
        plan.roots.forEach { node(sb, it, "", "", plan.analyzed) }
        val notes = notes(plan)
        if (notes.isNotEmpty()) {
            sb.append('\n')
            notes.forEach { sb.append("note: ").append(it).append('\n') }
        }
        // DuckDB reports a latency of 0 for statements it answers from metadata alone.
        plan.totalSeconds?.takeIf { it > 0 }?.let { sb.append("\ntotal %.3f s\n".format(java.util.Locale.ROOT, it)) }
        return sb.toString()
    }

    private fun node(sb: StringBuilder, n: PlanNode, lead: String, childLead: String, analyzed: Boolean) {
        sb.append(lead).append(n.name)
        n.table?.let { sb.append(' ').append(it) }
        n.info["Join Type"]?.let { sb.append("  ").append(it) }
        n.info["Conditions"]?.let { sb.append("  on ").append(oneLine(it)) }
        if (analyzed) {
            n.rows?.let { sb.append("  ").append(ResultText.grouped(it)).append(" rows") }
            n.rowsScanned?.takeIf { it > 0 }?.let { sb.append(", scanned ").append(ResultText.grouped(it)) }
            n.seconds?.let { sb.append("  %.4f s".format(java.util.Locale.ROOT, it)) }
        } else {
            n.estimatedRows?.let { sb.append("  ~").append(ResultText.grouped(it)).append(" rows") }
        }
        sb.append('\n')
        val details = buildList {
            n.info["Filters"]?.let { add("filters: " + oneLine(it)) }
            n.info["Expression"]?.let { add("expression: " + oneLine(it)) }
            n.info["Aggregates"]?.let { add("aggregates: " + oneLine(it)) }
            n.info["Groups"]?.let { add("groups: " + oneLine(it)) }
            if (n.isScan) n.info["Projections"]?.takeIf { it.isNotBlank() }?.let { add("columns: " + oneLine(it)) }
        }
        val detailLead = childLead + if (n.children.isEmpty()) "   " else "│  "
        details.forEach { sb.append(detailLead).append(it).append('\n') }
        n.children.forEachIndexed { i, c ->
            val last = i == n.children.lastIndex
            node(sb, c, childLead + if (last) "└─ " else "├─ ", childLead + if (last) "   " else "│  ", analyzed)
        }
    }

    fun notes(plan: QueryPlan): List<String> {
        val out = ArrayList<String>()
        for (n in plan.nodes()) {
            val rows = n.rowsScanned ?: n.estimatedRows ?: 0L
            if (n.isScan && n.info["Filters"].isNullOrBlank() && rows >= LARGE_SCAN_ROWS) {
                val what = n.table ?: "a table"
                val hist = if (what.endsWith(ColumnReport.HIST_SUFFIX)) " (history keeps every change: filter on _cdc_commit_ts or the key)" else ""
                out += "reads every row of $what, about ${ResultText.grouped(rows)}$hist"
            }
            if (n.name == "CROSS_PRODUCT" || n.name == "BLOCKWISE_NL_JOIN") {
                out += "${n.name}: a join without an equality condition compares every pair of rows"
            }
        }
        if (plan.analyzed) {
            val timed = plan.nodes().filter { (it.seconds ?: 0.0) > 0.0 }.toList()
            val total = timed.sumOf { it.seconds!! }
            val worst = timed.maxByOrNull { it.seconds!! }
            if (worst != null && total > 0.5 && worst.seconds!! > total / 2) {
                out += "${worst.name}${worst.table?.let { " $it" } ?: ""} takes %.0f%% of the operators' time".format(java.util.Locale.ROOT, worst.seconds!! * 100 / total)
            }
        }
        return out.distinct()
    }

    private fun oneLine(s: String): String = s.replace(Regex("\\s*\\n\\s*"), " ").trim()
}

/**
 * Just enough JSON for DuckDB's plans: objects, arrays, strings with escapes, numbers, true,
 * false, null. Numbers come back as [Long] when integral, else [Double].
 */
object PlanJson {
    fun parse(text: String): Any? {
        val p = Parser(text)
        val v = p.value()
        p.skipSpace()
        require(p.done()) { "trailing text after JSON at ${p.pos}" }
        return v
    }

    private class Parser(val s: String) {
        var pos = 0

        fun done() = pos >= s.length

        fun skipSpace() {
            while (pos < s.length && s[pos].isWhitespace()) pos++
        }

        /** The character at [pos]; a document that ends here is cut short. */
        fun at(): Char {
            require(pos < s.length) { "JSON ended early at $pos" }
            return s[pos]
        }

        fun value(): Any? {
            skipSpace()
            require(pos < s.length) { "JSON ended early" }
            return when (val c = s[pos]) {
                '{' -> obj()
                '[' -> arr()
                '"' -> str()
                't' -> word("true", true)
                'f' -> word("false", false)
                'n' -> word("null", null)
                else -> if (c == '-' || c.isDigit()) num() else throw IllegalArgumentException("unexpected '$c' at $pos")
            }
        }

        private fun obj(): Map<String, Any?> {
            pos++
            val out = LinkedHashMap<String, Any?>()
            skipSpace()
            if (at() == '}') { pos++; return out }
            while (true) {
                skipSpace()
                val k = str()
                skipSpace()
                require(at() == ':') { "expected ':' at $pos" }
                pos++
                out[k] = value()
                skipSpace()
                when (at()) {
                    ',' -> pos++
                    '}' -> { pos++; return out }
                    else -> throw IllegalArgumentException("expected ',' or '}' at $pos")
                }
            }
        }

        private fun arr(): List<Any?> {
            pos++
            val out = ArrayList<Any?>()
            skipSpace()
            if (at() == ']') { pos++; return out }
            while (true) {
                out += value()
                skipSpace()
                when (at()) {
                    ',' -> pos++
                    ']' -> { pos++; return out }
                    else -> throw IllegalArgumentException("expected ',' or ']' at $pos")
                }
            }
        }

        private fun str(): String {
            require(at() == '"') { "expected a string at $pos" }
            pos++
            val sb = StringBuilder()
            while (true) {
                require(pos < s.length) { "unterminated string" }
                val c = s[pos++]
                when (c) {
                    '"' -> return sb.toString()
                    '\\' -> {
                        val e = at()
                        pos++
                        when (e) {
                            'n' -> sb.append('\n')
                            't' -> sb.append('\t')
                            'r' -> sb.append('\r')
                            'b' -> sb.append('\b')
                            'f' -> sb.append('\u000C')
                            'u' -> {
                                require(pos + 4 <= s.length) { "JSON ended inside an escape" }
                                sb.append(s.substring(pos, pos + 4).toInt(16).toChar()); pos += 4
                            }
                            else -> sb.append(e)
                        }
                    }
                    else -> sb.append(c)
                }
            }
        }

        private fun num(): Number {
            val start = pos
            while (pos < s.length && (s[pos].isDigit() || s[pos] in "+-.eE")) pos++
            val t = s.substring(start, pos)
            return t.toLongOrNull() ?: BigDecimal(t).toDouble()
        }

        private fun word(w: String, v: Any?): Any? {
            require(s.startsWith(w, pos)) { "unexpected text at $pos" }
            pos += w.length
            return v
        }
    }
}
