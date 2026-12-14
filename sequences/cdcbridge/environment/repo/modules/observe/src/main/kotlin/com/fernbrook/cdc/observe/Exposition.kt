package com.fernbrook.cdc.observe

import java.math.BigDecimal

/**
 * The Prometheus text exposition format, version 0.0.4: what the bridge's metrics endpoint serves
 * and `cdcctl metrics` prints. Only the parts this repository uses are modelled: counters and
 * gauges (and `untyped`, which a parsed foreign endpoint may carry), `# HELP` and `# TYPE` lines,
 * labels, and no timestamps (every sample is "now", the scrape's time).
 *
 * Output is deterministic: families sorted by name, samples by their label values, labels in the
 * order the family declares them. Two scrapes of the same state are byte-identical, which keeps
 * the tests simple and lets an operator `diff` two snapshots.
 */
enum class MetricType(val text: String) {
    COUNTER("counter"),
    GAUGE("gauge"),
    UNTYPED("untyped");

    companion object {
        fun of(text: String): MetricType = entries.firstOrNull { it.text == text }
            ?: throw IllegalArgumentException("unknown metric type '$text' (counter, gauge, untyped)")
    }
}

/** One sample: label values (in the family's label order) and the value. */
data class Sample(val labels: List<String>, val value: Double)

/**
 * A metric family: a name, a type, the help line, the label names every sample carries, and the
 * samples. Families are built with [MetricFamily.Builder]; a family with no samples is still
 * written (its HELP and TYPE lines), so a dashboard can tell "no slots" from "not collected".
 */
data class MetricFamily(
    val name: String,
    val type: MetricType,
    val help: String,
    val labelNames: List<String>,
    val samples: List<Sample>,
) {
    init {
        MetricNames.checkName(name)
        labelNames.forEach(MetricNames::checkLabel)
        require(labelNames.toSet().size == labelNames.size) { "$name: duplicate label name in ${labelNames.joinToString(", ")}" }
        if (type == MetricType.COUNTER) require(name.endsWith("_total")) { "$name: a counter's name ends in _total" }
        for (s in samples) {
            require(s.labels.size == labelNames.size) { "$name: a sample with ${s.labels.size} label value(s) for ${labelNames.size} label(s)" }
            if (type == MetricType.COUNTER) require(s.value.isNaN() || s.value >= 0.0) { "$name: a counter cannot be negative (${s.value})" }
        }
        val keys = samples.map { it.labels }
        require(keys.toSet().size == keys.size) { "$name: two samples with the same labels" }
    }

    /** The value of the sample whose labels are [labels] (by name), or null. */
    fun value(vararg labels: Pair<String, String>): Double? {
        val wanted = labels.toMap()
        require(wanted.keys == labelNames.toSet()) { "$name is labelled by ${labelNames.joinToString(", ")}" }
        return samples.firstOrNull { s -> labelNames.indices.all { s.labels[it] == wanted[labelNames[it]] } }?.value
    }

    class Builder(private val name: String, private val type: MetricType, private val help: String, private vararg val labelNames: String) {
        private val samples = ArrayList<Sample>()

        fun add(value: Number, vararg labels: String): Builder {
            samples += Sample(labels.toList(), value.toDouble())
            return this
        }

        fun add(value: Boolean, vararg labels: String): Builder = add(if (value) 1 else 0, *labels)

        fun build(): MetricFamily = MetricFamily(name, type, help, labelNames.toList(), samples.toList())
    }

    companion object {
        fun gauge(name: String, help: String, vararg labelNames: String) = Builder(name, MetricType.GAUGE, help, *labelNames)
        fun counter(name: String, help: String, vararg labelNames: String) = Builder(name, MetricType.COUNTER, help, *labelNames)
    }
}

/** Name rules of the format, and the house's prefix. */
object MetricNames {
    /** Every metric this repository exports starts with it (conventions: one namespace per service). */
    const val PREFIX = "cdc_"

    private val NAME = Regex("[a-zA-Z_:][a-zA-Z0-9_:]*")
    private val LABEL = Regex("[a-zA-Z_][a-zA-Z0-9_]*")

    fun checkName(name: String) {
        require(NAME.matches(name)) { "'$name' is not a metric name" }
    }

    fun checkLabel(name: String) {
        require(LABEL.matches(name)) { "'$name' is not a label name" }
        require(!name.startsWith("__")) { "'$name': label names starting with __ are reserved" }
    }
}

/** Writes families in the text format. */
object ExpositionWriter {
    const val CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

    fun write(families: Collection<MetricFamily>): String = buildString {
        for (f in families.sortedBy { it.name }) {
            append("# HELP ").append(f.name).append(' ').append(escapeHelp(f.help)).append('\n')
            append("# TYPE ").append(f.name).append(' ').append(f.type.text).append('\n')
            for (s in f.samples.sortedWith(LABEL_ORDER)) {
                append(f.name)
                if (f.labelNames.isNotEmpty()) {
                    append('{')
                    f.labelNames.forEachIndexed { i, l ->
                        if (i > 0) append(',')
                        append(l).append("=\"").append(escapeLabel(s.labels[i])).append('"')
                    }
                    append('}')
                }
                append(' ').append(number(s.value)).append('\n')
            }
        }
    }

    /**
     * A value as the format spells it: integers without a fraction (LSNs and counts stay exact up
     * to 2^53, which no position or count here reaches), other values in plain decimal, and
     * `NaN`, `+Inf`, `-Inf`.
     */
    fun number(v: Double): String = when {
        v.isNaN() -> "NaN"
        v == Double.POSITIVE_INFINITY -> "+Inf"
        v == Double.NEGATIVE_INFINITY -> "-Inf"
        v == Math.rint(v) && Math.abs(v) < 1e15 -> v.toLong().toString()
        else -> BigDecimal(v.toString()).stripTrailingZeros().toPlainString()
    }

    fun escapeHelp(text: String): String = text.replace("\\", "\\\\").replace("\n", "\\n")

    fun escapeLabel(text: String): String = text.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n")

    private val LABEL_ORDER = Comparator<Sample> { a, b ->
        for (i in a.labels.indices) {
            val c = a.labels[i].compareTo(b.labels[i])
            if (c != 0) return@Comparator c
        }
        0
    }
}

/**
 * Reads the text format back: `cdcctl metrics` reads a running bridge's endpoint through it (to
 * filter and lay out what it fetched), and the tests check that what the writer emits parses to
 * the same families. It accepts what Prometheus' own parser accepts for the parts modelled here;
 * sample timestamps are read and dropped, and a sample without a preceding TYPE line makes an
 * `untyped` family, as in Prometheus.
 */
object ExpositionParser {
    fun parse(text: String): List<MetricFamily> {
        val order = ArrayList<String>()
        val types = HashMap<String, MetricType>()
        val helps = HashMap<String, String>()
        val labelNames = HashMap<String, List<String>>()
        val samples = HashMap<String, MutableList<Sample>>()

        fun family(name: String) {
            if (name !in samples) { order += name; samples[name] = ArrayList() }
        }

        text.lineSequence().forEachIndexed { index, raw ->
            val line = raw.trimEnd('\r')
            val where = "line ${index + 1}"
            when {
                line.isBlank() -> Unit
                line.startsWith("# HELP ") -> {
                    val rest = line.removePrefix("# HELP ")
                    val name = rest.substringBefore(' ')
                    family(name)
                    helps[name] = unescapeHelp(if (rest.contains(' ')) rest.substringAfter(' ') else "")
                }
                line.startsWith("# TYPE ") -> {
                    val parts = line.removePrefix("# TYPE ").trim().split(Regex("\\s+"))
                    require(parts.size == 2) { "$where: a TYPE line names a metric and a type" }
                    family(parts[0])
                    require(samples[parts[0]].isNullOrEmpty()) { "$where: TYPE for ${parts[0]} after its samples" }
                    types[parts[0]] = MetricType.of(parts[1])
                }
                line.startsWith("#") -> Unit
                else -> {
                    val (name, labels, value) = sampleLine(line, where)
                    family(name)
                    val names = labels.map { it.first }
                    val known = labelNames.getOrPut(name) { names }
                    require(known.toSet() == names.toSet()) { "$where: $name is labelled by ${known.joinToString(", ")}, not ${names.joinToString(", ")}" }
                    val byName = labels.toMap()
                    samples.getValue(name) += Sample(known.map { byName.getValue(it) }, value)
                }
            }
        }
        return order.map { name ->
            MetricFamily(name, types[name] ?: MetricType.UNTYPED, helps[name] ?: "", labelNames[name] ?: emptyList(), samples.getValue(name))
        }
    }

    private fun sampleLine(line: String, where: String): Triple<String, List<Pair<String, String>>, Double> {
        var i = 0
        while (i < line.length && line[i] != '{' && line[i] != ' ' && line[i] != '\t') i++
        val name = line.substring(0, i)
        require(name.isNotEmpty()) { "$where: no metric name" }
        val labels = ArrayList<Pair<String, String>>()
        if (i < line.length && line[i] == '{') {
            i++
            while (true) {
                while (i < line.length && line[i] == ' ') i++
                require(i < line.length) { "$where: unterminated label set" }
                if (line[i] == '}') { i++; break }
                val eq = line.indexOf('=', i)
                require(eq > i) { "$where: a label without a value" }
                val label = line.substring(i, eq).trim()
                i = eq + 1
                require(i < line.length && line[i] == '"') { "$where: label $label's value is not quoted" }
                i++
                val value = StringBuilder()
                while (true) {
                    require(i < line.length) { "$where: unterminated value of label $label" }
                    val c = line[i]
                    if (c == '\\') {
                        require(i + 1 < line.length) { "$where: dangling escape" }
                        when (val e = line[i + 1]) {
                            'n' -> value.append('\n')
                            '\\' -> value.append('\\')
                            '"' -> value.append('"')
                            else -> throw IllegalArgumentException("$where: unknown escape \\$e")
                        }
                        i += 2
                    } else if (c == '"') {
                        i++
                        break
                    } else {
                        value.append(c); i++
                    }
                }
                require(labels.none { it.first == label }) { "$where: label $label twice" }
                labels += label to value.toString()
                while (i < line.length && line[i] == ' ') i++
                if (i < line.length && line[i] == ',') i++
            }
        }
        val rest = line.substring(i).trim().split(Regex("\\s+"))
        require(rest.isNotEmpty() && rest[0].isNotEmpty()) { "$where: $name has no value" }
        require(rest.size <= 2) { "$where: unexpected text after the value" }
        return Triple(name, labels, value(rest[0], where))
    }

    private fun value(text: String, where: String): Double = when (text) {
        "NaN" -> Double.NaN
        "+Inf", "Inf" -> Double.POSITIVE_INFINITY
        "-Inf" -> Double.NEGATIVE_INFINITY
        else -> text.toDoubleOrNull() ?: throw IllegalArgumentException("$where: '$text' is not a value")
    }

    private fun unescapeHelp(text: String): String {
        val out = StringBuilder()
        var i = 0
        while (i < text.length) {
            val c = text[i]
            if (c == '\\' && i + 1 < text.length && (text[i + 1] == 'n' || text[i + 1] == '\\')) {
                out.append(if (text[i + 1] == 'n') '\n' else '\\')
                i += 2
            } else {
                out.append(c); i++
            }
        }
        return out.toString()
    }
}
