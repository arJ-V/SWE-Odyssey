package com.fernbrook.cdc.source

import java.math.BigDecimal

/**
 * Column-aligned text for the source reports: a header row and data rows, each column as wide as
 * its widest cell, two spaces apart, the last column not padded (so lines carry no trailing
 * blanks and diff cleanly).
 */
class TextTable(private val header: List<String>, private val indent: String = "  ") {
    private val rows = ArrayList<List<String>>()

    fun row(vararg cells: Any?) = row(cells.map { it?.toString() ?: "-" })

    fun row(cells: List<String>) {
        require(cells.size == header.size) { "a row of ${cells.size} cell(s) for ${header.size} column(s)" }
        rows += cells
    }

    val isEmpty: Boolean get() = rows.isEmpty()

    fun render(): String {
        val all = listOf(header) + rows
        val widths = header.indices.map { i -> all.maxOf { it[i].length } }
        return all.joinToString("") { cells ->
            indent + cells.mapIndexed { i, c -> if (i == cells.lastIndex) c else c.padEnd(widths[i]) }.joinToString("  ").trimEnd() + "\n"
        }
    }
}

/**
 * JSON for the reports' `--json` output, indented two spaces, keys in the order they were put
 * (callers build maps with [linkedMapOf], so the order is fixed and output is deterministic).
 * `com.fernbrook.cdc.core.Json` stays the compact writer for values the warehouse stores.
 */
object PrettyJson {
    fun write(value: Any?): String = StringBuilder().also { append(it, value, 0) }.append('\n').toString()

    private fun append(out: StringBuilder, value: Any?, depth: Int) {
        when (value) {
            null -> out.append("null")
            is Boolean -> out.append(value)
            is BigDecimal -> out.append(value.toPlainString())
            is Double -> out.append(if (value.isFinite()) value.toString() else "null")
            is Number -> out.append(value)
            is Map<*, *> -> {
                if (value.isEmpty()) { out.append("{}"); return }
                out.append("{\n")
                value.entries.forEachIndexed { i, (k, v) ->
                    indent(out, depth + 1); string(out, k.toString()); out.append(": "); append(out, v, depth + 1)
                    out.append(if (i == value.size - 1) "\n" else ",\n")
                }
                indent(out, depth); out.append('}')
            }
            is Iterable<*> -> {
                val items = value.toList()
                if (items.isEmpty()) { out.append("[]"); return }
                if (items.all { it == null || it is String || it is Number || it is Boolean }) {
                    out.append('[')
                    items.forEachIndexed { i, v -> if (i > 0) out.append(", "); append(out, v, depth) }
                    out.append(']')
                    return
                }
                out.append("[\n")
                items.forEachIndexed { i, v ->
                    indent(out, depth + 1); append(out, v, depth + 1)
                    out.append(if (i == items.size - 1) "\n" else ",\n")
                }
                indent(out, depth); out.append(']')
            }
            else -> string(out, value.toString())
        }
    }

    private fun indent(out: StringBuilder, depth: Int) {
        repeat(depth) { out.append("  ") }
    }

    private fun string(out: StringBuilder, s: String) {
        out.append('"')
        for (c in s) {
            when (c) {
                '"' -> out.append("\\\"")
                '\\' -> out.append("\\\\")
                '\n' -> out.append("\\n")
                '\r' -> out.append("\\r")
                '\t' -> out.append("\\t")
                else -> if (c < ' ') out.append("\\u%04x".format(c.code)) else out.append(c)
            }
        }
        out.append('"')
    }
}
