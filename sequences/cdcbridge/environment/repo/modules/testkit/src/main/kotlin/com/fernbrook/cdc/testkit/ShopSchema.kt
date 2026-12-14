package com.fernbrook.cdc.testkit

import com.fernbrook.cdc.core.PgTypeCatalog
import com.fernbrook.cdc.core.RelationColumn
import com.fernbrook.cdc.core.RelationMessage
import com.fernbrook.cdc.core.TypeModifiers
import com.fernbrook.cdc.warehouse.SqlScript

/** One column of a fixture table: its name, its type as `format_type` prints it, OID and typmod. */
data class FixtureColumn(val name: String, val type: String, val typeOid: Int, val typmod: Int, val notNull: Boolean)

/**
 * A table of a fixture schema. [relation] gives the Relation message the source would send for it
 * (identity `d`, the key columns flagged), so a test can stream changes of a table that exists, with
 * the same shape, in a scratch database.
 */
data class FixtureTable(val schema: String, val name: String, val columns: List<FixtureColumn>, val key: List<String>) {
    val qualifiedName: String get() = "$schema.$name"
    val columnNames: List<String> get() = columns.map { it.name }

    fun column(name: String): FixtureColumn =
        columns.firstOrNull { it.name == name } ?: throw IllegalArgumentException("$qualifiedName has no column $name")

    /** (name, type OID, typmod), the form `PgOutputBuilder.relation` takes. */
    val relationColumns: List<Triple<String, Int, Int>> get() = columns.map { Triple(it.name, it.typeOid, it.typmod) }

    /**
     * The Relation message for this shape. The source flags the identity's columns: the key under
     * `d`, every column under `f`, none under `n` (an `i` identity is an index the fixture does
     * not have, so it is refused).
     */
    fun relation(relationId: Int, identity: Char = 'd'): RelationMessage {
        val flagged: (String) -> Boolean = when (identity) {
            'd' -> { c -> c in key }
            'f' -> { _ -> true }
            'n' -> { _ -> false }
            else -> throw IllegalArgumentException("$qualifiedName: identity '$identity' needs an index; build that relation by hand")
        }
        return RelationMessage(relationId, schema, name, identity, columns.map { RelationColumn(flagged(it.name), it.name, it.typeOid, it.typmod) })
    }

    /** The identity columns' flags as the source sets them, for `PgOutputBuilder.relation`. */
    fun identityColumns(identity: Char = 'd'): Set<String> = relation(0, identity).identityColumns.toSet()

    /** The table with [extra] columns added at the end, as `ALTER TABLE ... ADD COLUMN` leaves it. */
    fun withColumns(vararg extra: FixtureColumn): FixtureTable = copy(columns = columns + extra)

    /** The table without [names], as `ALTER TABLE ... DROP COLUMN` leaves it. */
    fun withoutColumns(vararg names: String): FixtureTable {
        require(names.none { it in key }) { "$qualifiedName: cannot drop key column(s) ${names.filter { it in key }}" }
        return copy(columns = columns.filter { it.name !in names })
    }

    /** `CREATE TABLE` for this shape, in the fixture file's dialect. */
    fun ddl(): String = buildString {
        append("CREATE TABLE $qualifiedName (\n")
        for (c in columns) append("    ${c.name} ${c.type}${if (c.notNull) " NOT NULL" else ""},\n")
        append("    PRIMARY KEY (${key.joinToString(", ")})\n);")
    }
}

class FixtureSchemaException(message: String) : RuntimeException(message)

/**
 * The shop's replicated tables as their contract pages describe them (`testkit/shop-schema.sql`),
 * parsed into [FixtureTable]s. The same file creates them in a scratch database
 * ([ScratchDatabase.createShop]), so a Relation message built from a [FixtureTable] matches what
 * a real source sends for the scratch table.
 */
class ShopSchema(val tables: List<FixtureTable>, val sql: String) {
    fun table(name: String): FixtureTable =
        tables.firstOrNull { it.name == name || it.qualifiedName == name }
            ?: throw IllegalArgumentException("no table $name in the fixture schema (${tables.map { it.name }})")

    /** The table whose qualified name is [qualified], or null. */
    fun forSource(qualified: String): FixtureTable? = tables.firstOrNull { it.qualifiedName == qualified }

    val schemas: Set<String> get() = tables.map { it.schema }.toSet()

    companion object {
        const val RESOURCE = "/testkit/shop-schema.sql"

        /** The shop's fixture, from testkit's resources. */
        fun load(): ShopSchema {
            val text = ShopSchema::class.java.getResourceAsStream(RESOURCE)?.use { String(it.readAllBytes()) }
                ?: throw FixtureSchemaException("testkit resource $RESOURCE is missing")
            return parse(text)
        }

        private val CREATE = Regex("""(?is)CREATE\s+TABLE\s+([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\s*\((.*)\)""")
        private val PRIMARY_KEY = Regex("""(?i)PRIMARY\s+KEY\s*\(([^)]*)\)""")
        private val COLUMN = Regex("""(?i)([a-z_][a-z0-9_]*)\s+(.+?)(\s+NOT\s+NULL)?""")

        /**
         * Parses the fixture dialect: `CREATE SCHEMA`, then one `CREATE TABLE schema.name (...)` per
         * table with one column per line and `PRIMARY KEY (...)` last. Anything else is refused, so a
         * construct the parser would misread cannot slip into the file.
         */
        fun parse(sql: String): ShopSchema {
            val tables = ArrayList<FixtureTable>()
            for (statement in SqlScript.split(sql)) {
                val flat = statement.trim()
                if (flat.matches(Regex("""(?i)CREATE\s+SCHEMA\s+[a-z_][a-z0-9_]*"""))) continue
                val m = CREATE.matchEntire(flat) ?: throw FixtureSchemaException("not a fixture statement: ${flat.take(60)}")
                val (schema, name, body) = m.destructured
                val lines = splitTopLevel(body)
                val keyLine = lines.lastOrNull()?.let { PRIMARY_KEY.matchEntire(it) }
                    ?: throw FixtureSchemaException("$schema.$name: the last line must be PRIMARY KEY (...)")
                val key = keyLine.groupValues[1].split(',').map { it.trim() }.filter { it.isNotEmpty() }
                val columns = lines.dropLast(1).map { column("$schema.$name", it) }
                val names = columns.map { it.name }
                val twice = names.groupingBy { it }.eachCount().filterValues { it > 1 }.keys
                if (twice.isNotEmpty()) throw FixtureSchemaException("$schema.$name: columns listed twice: $twice")
                val unknownKey = key.filter { it !in names }
                if (unknownKey.isNotEmpty()) throw FixtureSchemaException("$schema.$name: key column(s) $unknownKey are not columns")
                if (tables.any { it.schema == schema && it.name == name }) throw FixtureSchemaException("$schema.$name: defined twice")
                tables += FixtureTable(schema, name, columns, key)
            }
            return ShopSchema(tables, sql)
        }

        private fun column(table: String, line: String): FixtureColumn {
            val m = COLUMN.matchEntire(line.trim()) ?: throw FixtureSchemaException("$table: cannot read column '$line'")
            val name = m.groupValues[1]
            val declared = m.groupValues[2].trim()
            val notNull = m.groupValues[3].isNotEmpty()
            val info = PgTypeCatalog.byName(declared) ?: throw FixtureSchemaException("$table.$name: unknown type '$declared'")
            val typmod = typmod(table, name, declared)
            return FixtureColumn(name, TypeModifiers.format(info.oid, typmod), info.oid, typmod, notNull)
        }

        /** numeric(p,s) and the character types' lengths; every other type has no modifier here. */
        private fun typmod(table: String, column: String, declared: String): Int {
            val args = Regex("""\(([^)]*)\)""").find(declared)?.groupValues?.get(1)?.split(',')?.map { it.trim().toInt() }
                ?: return -1
            val base = declared.substringBefore('(').trim().lowercase()
            return when {
                base == "numeric" || base == "decimal" -> TypeModifiers.numericTypmod(args[0], args.getOrElse(1) { 0 })
                base in setOf("varchar", "character varying", "char", "character", "bpchar") -> args[0] + 4
                else -> throw FixtureSchemaException("$table.$column: the fixture dialect has no modifier for '$base'")
            }
        }

        /** The body's lines split at commas outside parentheses (numeric(14,2) stays whole). */
        private fun splitTopLevel(body: String): List<String> {
            val out = ArrayList<String>()
            val cur = StringBuilder()
            var depth = 0
            for (c in body) {
                when {
                    c == '(' -> { depth++; cur.append(c) }
                    c == ')' -> { depth--; cur.append(c) }
                    c == ',' && depth == 0 -> { out += cur.toString().trim(); cur.clear() }
                    else -> cur.append(c)
                }
            }
            if (cur.isNotBlank()) out += cur.toString().trim()
            return out.map { it.replace(Regex("\\s+"), " ") }
        }
    }
}
