package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.Json
import com.fernbrook.cdc.policy.Decision
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.TablePolicy
import com.fernbrook.cdc.warehouse.Warehouse

/**
 * Old tuples history recorded in the clear (ADR 0009). Before the history writer masked `_old_key`,
 * it stored the old tuple's identity columns as the source sent them: under REPLICA IDENTITY FULL
 * that is the whole old row, personal data included. [mask] masks each value of those old tuples
 * under the table's policy, as the history writer does now, and keeps every history row. A value
 * already masked (a hash decision's 64 hex digits) is left as it is, so a second run changes nothing.
 */
class OldTupleMasking(private val warehouse: Warehouse, private val masker: Masker) {

    /** Masks the old tuples of `hist.<table>_changes`; returns how many rows changed. */
    fun mask(table: TablePolicy): Int {
        val hist = "hist.${table.name}_changes"
        val rows = warehouse.query("SELECT _cdc_lsn, _cdc_seq, _old_key FROM $hist WHERE _old_key IS NOT NULL") {
            Triple(it.getLong(1), it.getInt(2), it.getString(3))
        }
        var changed = 0
        warehouse.transaction { conn ->
            conn.prepareStatement("UPDATE $hist SET _old_key = ? WHERE _cdc_lsn = ? AND _cdc_seq = ? AND _old_key = ?").use { st ->
                for ((lsn, seq, text) in rows) {
                    val old = FlatJson.parse(text)
                    val masked = old.mapValues { (c, v) -> maskOne(table.decide(c, old), v) }
                    val out = Json.write(masked)
                    if (out == text) continue
                    st.setString(1, out)
                    st.setLong(2, lsn)
                    st.setInt(3, seq)
                    st.setString(4, text)
                    changed += st.executeUpdate()
                }
            }
        }
        return changed
    }

    private fun maskOne(decision: Decision, value: String?): String? = when {
        value == null -> null
        decision is Decision.Hash && HASHED.matches(value) -> value
        else -> Applier.bindText(masker.apply(decision, value))
    }

    private companion object {
        val HASHED = Regex("[0-9a-f]{64}")
    }
}

/** Reads the flat JSON objects [Json] writes for `_old_key`: string or null values (numbers as text). */
internal object FlatJson {
    fun parse(text: String): Map<String, String?> {
        val out = LinkedHashMap<String, String?>()
        var i = skip(text, 0)
        require(text[i] == '{') { "not a JSON object: ${text.take(40)}" }
        i = skip(text, i + 1)
        if (text[i] == '}') return out
        while (true) {
            val (key, afterKey) = string(text, i)
            i = skip(text, afterKey)
            require(text[i] == ':') { "expected ':' at $i" }
            i = skip(text, i + 1)
            when {
                text[i] == '"' -> string(text, i).let { (v, next) -> out[key] = v; i = next }
                text.startsWith("null", i) -> { out[key] = null; i += 4 }
                else -> {
                    val end = text.indexOfAny(charArrayOf(',', '}'), i)
                    out[key] = text.substring(i, end).trim()
                    i = end
                }
            }
            i = skip(text, i)
            if (text[i] == '}') return out
            require(text[i] == ',') { "expected ',' at $i" }
            i = skip(text, i + 1)
        }
    }

    private fun skip(text: String, from: Int): Int {
        var i = from
        while (i < text.length && text[i].isWhitespace()) i++
        return i
    }

    private fun string(text: String, from: Int): Pair<String, Int> {
        require(text[from] == '"') { "expected a string at $from" }
        val sb = StringBuilder()
        var i = from + 1
        while (text[i] != '"') {
            if (text[i] == '\\') {
                when (val e = text[i + 1]) {
                    'n' -> sb.append('\n')
                    'r' -> sb.append('\r')
                    't' -> sb.append('\t')
                    'u' -> { sb.append(text.substring(i + 2, i + 6).toInt(16).toChar()); i += 4 }
                    else -> sb.append(e)
                }
                i += 2
            } else {
                sb.append(text[i])
                i++
            }
        }
        return sb.toString() to i + 1
    }
}
