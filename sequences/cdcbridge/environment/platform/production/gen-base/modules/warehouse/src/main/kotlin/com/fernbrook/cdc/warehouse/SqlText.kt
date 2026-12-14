package com.fernbrook.cdc.warehouse

/**
 * Small, careful helpers for SQL the read-only warehouse tools build or forward: identifiers and
 * literals quoted the DuckDB way, qualified names checked before they reach a statement, and the
 * one-line form the admin socket needs (it reads one line per request, so a `--` comment in a
 * multi-line statement would swallow everything after it once the newlines are gone).
 */
object SqlText {
    private val PLAIN_IDENTIFIER = Regex("[a-z_][a-z0-9_]*")
    private val NAME_PART = Regex("[A-Za-z_][A-Za-z0-9_\$]*")

    /** `"name"`, with embedded quotes doubled; plain lower-case names are left bare. */
    fun ident(name: String): String =
        if (PLAIN_IDENTIFIER.matches(name) && name.uppercase() !in RESERVED) name else "\"" + name.replace("\"", "\"\"") + "\""

    /** `'text'`, with embedded quotes doubled. */
    fun literal(value: String): String = "'" + value.replace("'", "''") + "'"

    /** `schema.table`, each part quoted only when it must be. */
    fun qualified(schema: String, table: String): String = ident(schema) + "." + ident(table)

    /**
     * Splits `schema.table` (or a bare `table`, in [defaultSchema]) into its parts. Only plain
     * names are accepted: the tools that take a table name put it into SQL, and a name that needs
     * quoting is never one of the warehouse's own (catalog.yaml uses plain names throughout).
     */
    fun parseQualified(text: String, defaultSchema: String? = null): Pair<String, String> {
        val parts = text.trim().split('.')
        val (schema, table) = when (parts.size) {
            1 -> (defaultSchema ?: throw IllegalArgumentException("'$text': give the table as schema.table")) to parts[0]
            2 -> parts[0] to parts[1]
            else -> throw IllegalArgumentException("'$text' is not a table name (schema.table)")
        }
        require(NAME_PART.matches(schema) && NAME_PART.matches(table)) { "'$text' is not a plain schema.table name" }
        return schema to table
    }

    /**
     * The statement on one line: `--` comments dropped, block comments kept (they may carry
     * options, see [AdminRequest]), and every run of whitespace outside quotes collapsed to one
     * space. Text inside quotes is kept byte for byte, newlines included: a string literal with a
     * newline cannot be sent over the socket, and [oneLine] says so rather than change the value.
     */
    fun oneLine(sql: String): String {
        val out = StringBuilder(sql.length)
        var i = 0
        var quote: Char? = null
        var pendingSpace = false
        while (i < sql.length) {
            val c = sql[i]
            when {
                quote != null -> {
                    require(c != '\n' && c != '\r') { "a quoted value spans lines; the admin socket takes one line per statement" }
                    out.append(c)
                    if (c == quote) quote = null
                }
                c == '-' && i + 1 < sql.length && sql[i + 1] == '-' -> {
                    while (i < sql.length && sql[i] != '\n') i++
                    pendingSpace = out.isNotEmpty()
                    continue
                }
                c == '/' && i + 1 < sql.length && sql[i + 1] == '*' -> {
                    val end = sql.indexOf("*/", i + 2)
                    require(end >= 0) { "an unterminated /* comment */" }
                    if (pendingSpace) { out.append(' '); pendingSpace = false }
                    out.append(sql, i, end + 2)
                    i = end + 2
                    pendingSpace = true
                    continue
                }
                c.isWhitespace() -> pendingSpace = out.isNotEmpty()
                else -> {
                    if (pendingSpace) { out.append(' '); pendingSpace = false }
                    if (c == '\'' || c == '"') quote = c
                    out.append(c)
                }
            }
            i++
        }
        require(quote == null) { "an unterminated quoted value" }
        return out.toString().trimEnd(';', ' ')
    }

    /** The first keyword of a statement, upper-cased, after leading comments and parentheses. */
    fun leadingKeyword(sql: String): String {
        var i = 0
        while (i < sql.length) {
            val c = sql[i]
            when {
                c.isWhitespace() || c == '(' -> i++
                c == '-' && i + 1 < sql.length && sql[i + 1] == '-' -> {
                    while (i < sql.length && sql[i] != '\n') i++
                }
                c == '/' && i + 1 < sql.length && sql[i + 1] == '*' -> {
                    val end = sql.indexOf("*/", i + 2)
                    i = if (end < 0) sql.length else end + 2
                }
                else -> break
            }
        }
        val start = i
        while (i < sql.length && (sql[i].isLetter() || sql[i] == '_')) i++
        return sql.substring(start, i).uppercase()
    }

    /** What a statement does, by its leading keyword (see [StatementKind]). */
    fun kind(sql: String): StatementKind {
        val word = leadingKeyword(sql)
        return when (word) {
            "SELECT", "WITH", "VALUES", "FROM", "TABLE", "SHOW", "DESCRIBE", "SUMMARIZE" -> StatementKind.READ
            "EXPLAIN" -> {
                val rest = sql.trimStart().drop("EXPLAIN".length).trimStart()
                if (rest.uppercase().startsWith("ANALYZE")) {
                    if (kind(rest.drop("ANALYZE".length)) == StatementKind.READ) StatementKind.READ else StatementKind.WRITE
                } else StatementKind.READ
            }
            "PRAGMA" -> if (READ_PRAGMAS.any { sql.contains(it, ignoreCase = true) }) StatementKind.READ else StatementKind.SETTING
            "INSERT", "UPDATE", "DELETE", "MERGE", "COPY", "TRUNCATE" -> StatementKind.WRITE
            "CREATE", "ALTER", "DROP", "COMMENT" -> StatementKind.SCHEMA
            "BEGIN", "COMMIT", "ROLLBACK", "ABORT", "START", "END", "CHECKPOINT", "FORCE", "VACUUM" -> StatementKind.CONTROL
            "SET", "RESET", "USE", "LOAD", "INSTALL", "ATTACH", "DETACH", "EXPORT", "IMPORT", "CALL" -> StatementKind.SETTING
            "" -> StatementKind.EMPTY
            else -> StatementKind.OTHER
        }
    }

    /** Pragmas that only read (the table functions of the same names are reads too). */
    private val READ_PRAGMAS = listOf("database_size", "storage_info", "table_info", "show_tables", "show_databases", "version", "metadata_info")

    /** Words DuckDB will not take as a bare identifier in every position; quoted when used as names. */
    private val RESERVED = setOf(
        "ALL", "ANALYSE", "ANALYZE", "AND", "ANY", "ARRAY", "AS", "ASC", "ASYMMETRIC", "BOTH", "CASE", "CAST", "CHECK",
        "COLLATE", "COLUMN", "CONSTRAINT", "CREATE", "DEFAULT", "DEFERRABLE", "DESC", "DESCRIBE", "DISTINCT", "DO",
        "ELSE", "END", "EXCEPT", "FALSE", "FETCH", "FOR", "FOREIGN", "FROM", "GRANT", "GROUP", "HAVING", "IN", "INITIALLY",
        "INTERSECT", "INTO", "LATERAL", "LEADING", "LIMIT", "NOT", "NULL", "OFFSET", "ON", "ONLY", "OR", "ORDER",
        "PIVOT", "PLACING", "PRIMARY", "QUALIFY", "REFERENCES", "RETURNING", "SELECT", "SHOW", "SOME", "SUMMARIZE",
        "SYMMETRIC", "TABLE", "THEN", "TO", "TRAILING", "TRUE", "UNION", "UNIQUE", "UNPIVOT", "USING", "VARIADIC",
        "WHEN", "WHERE", "WINDOW", "WITH",
    )
}

/**
 * A statement's effect, for the tools that must not run what they were not asked to: `wh explain
 * --analyze` executes its statement, so it takes reads only.
 */
enum class StatementKind(val describes: String) {
    READ("reads rows or the catalog"),
    WRITE("changes rows"),
    SCHEMA("changes the schema"),
    CONTROL("controls a transaction or storage"),
    SETTING("changes a setting or attaches a database"),
    EMPTY("is empty"),
    OTHER("is not a statement these tools know"),
}
