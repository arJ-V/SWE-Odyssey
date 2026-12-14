package com.fernbrook.cdc.bootstrap

/**
 * A table's merge key as the source types it, for reading the table in key ranges: each chunk is
 * `WHERE (k1, k2) > (last k1, last k2) ORDER BY k1, k2 LIMIT n`.
 *
 * Postgres compares row values left to right, column by column, with each column's default
 * operator class and collation: the same order `ORDER BY k1, k2` sorts in. So the rows after the
 * last row of one chunk are exactly the rows the next chunk reads, none twice and none skipped,
 * provided no key column is NULL (a row comparison with a NULL is NULL, and the row would never
 * be read). [KeyRange.of] refuses a key with a nullable column for that reason; the merge keys
 * of tables.yaml are primary keys or unique indexes over NOT NULL columns (ADR 0014).
 *
 * The last row's key values come back as text (every column is read as `::text`, as the codec
 * table wants) and go back in as `CAST(? AS <type>)`, the type as `format_type` prints it. Text
 * output round-trips exactly for the key types the shop uses (integers, numeric, text, uuid,
 * dates and timestamps in the session's own time zone).
 */
class KeyRange private constructor(val columns: List<KeyColumn>, private val qualifier: String) {

    data class KeyColumn(val name: String, val type: String, val position: Int)

    /**
     * `ORDER BY` for the key, each column qualified by the relation's name. Qualified, a name
     * means the table's column; bare, Postgres takes it for the select list's column of that name,
     * which here is the column cast to text, and would sort `10` before `9`.
     */
    val orderBy: String get() = columns.joinToString(", ") { ref(it) }

    /** The predicate for the rows after a key, with one `?` per key column (bind the last key's values in order). */
    val afterPredicate: String
        get() = "(" + columns.joinToString(", ") { ref(it) } + ") > (" +
            columns.joinToString(", ") { "CAST(? AS ${it.type})" } + ")"

    private fun ref(k: KeyColumn): String = "$qualifier.${quote(k.name)}"

    /** The key of a row read as text, in key order, from the row's cells in select order. */
    fun keyOf(row: List<String?>): List<String> = columns.map { k ->
        row[k.position] ?: throw IllegalStateException("key column ${k.name} is NULL in a row read from the source")
    }

    companion object {
        /**
         * The key [key] of the relation [relation] (`schema.table`, as tables.yaml names it) whose
         * columns, in select order, are [columns] (name, type as `format_type` prints it, NOT NULL).
         */
        fun of(relation: String, key: List<String>, columns: List<Triple<String, String, Boolean>>): KeyRange {
            require(key.isNotEmpty()) { "a chunked read needs a key" }
            val byName = columns.withIndex().associateBy { it.value.first }
            return KeyRange(key.map { k ->
                val c = byName[k] ?: throw IllegalArgumentException("key column '$k' is not a column of the relation")
                require(c.value.third) {
                    "key column '$k' is nullable: rows with a NULL key cannot be read in key ranges; read the table whole"
                }
                KeyColumn(k, c.value.second, c.index)
            }, relation.split('.').joinToString(".") { quote(it) })
        }

        fun quote(name: String): String = "\"" + name.replace("\"", "\"\"") + "\""
    }
}
