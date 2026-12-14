package com.fernbrook.cdc.core

/** What a type created in the database is. */
enum class UserTypeKind { ENUM, DOMAIN, COMPOSITE, RANGE, BASE, UNKNOWN }

/**
 * A type the database defined (OID 16384 and up): an enum with its labels in sort order, a domain
 * over [baseOid], a range over [baseOid], or a type known only by name (from a Type message).
 */
data class UserType(
    val oid: Int,
    val namespace: String,
    val name: String,
    val kind: UserTypeKind,
    val labels: List<String> = emptyList(),
    val baseOid: Int? = null,
    val arrayOid: Int? = null,
) {
    val qualifiedName: String get() = "$namespace.$name"
}

/**
 * An enum value with its type and its position in the type's sort order. [ordinal] is null when
 * the label is not among the labels the registry loaded: `ALTER TYPE ... ADD VALUE` after the
 * load, which the server allows at any time.
 */
data class EnumValue(val type: String, val label: String, val ordinal: Int?) {
    override fun toString(): String = label
}

/**
 * The database's own types, by OID, for one source connection's lifetime. pgoutput sends a Type
 * message (`Y`) before the first Relation that uses a non-built-in type, naming it but not saying
 * what it is; the catalog says the rest. Two feeds, then:
 *
 * - [accept] each Type message as the stream delivers it;
 * - [loadCatalog] with rows of [ENUM_QUERY] and [TYPE_QUERY], read on any connection to the
 *   source database.
 *
 * User type OIDs differ between clusters (a restored snapshot keeps them, a dump and reload does
 * not), so nothing here is compiled in or written to the warehouse.
 */
class TypeRegistry {
    private val byOid = LinkedHashMap<Int, UserType>()
    private val arrayElement = HashMap<Int, Int>()

    /** Records the name a Type message gives; a later catalog load adds what kind of type it is. */
    fun accept(message: TypeMessage) {
        val known = byOid[message.oid]
        byOid[message.oid] = known?.copy(namespace = message.namespace, name = message.name)
            ?: UserType(message.oid, message.namespace, message.name, UserTypeKind.UNKNOWN)
    }

    fun register(type: UserType) {
        byOid[type.oid] = type
        type.arrayOid?.let { arrayElement[it] = type.oid }
    }

    /**
     * Loads the catalog's description of the database's types. [enumRows] are rows of
     * [ENUM_QUERY] (one per label, in sort order), [typeRows] rows of [TYPE_QUERY]. Rows are maps
     * of column name to text, as `Source.rows` returns them.
     */
    fun loadCatalog(typeRows: List<Map<String, String?>>, enumRows: List<Map<String, String?>>) {
        val labels = enumRows.groupBy({ it.getValue("oid")!!.toInt() }, { it.getValue("label")!! })
        for (r in typeRows) {
            val oid = r.getValue("oid")!!.toInt()
            val kind = when (r["typtype"]) {
                "e" -> UserTypeKind.ENUM
                "d" -> UserTypeKind.DOMAIN
                "c" -> UserTypeKind.COMPOSITE
                "r" -> UserTypeKind.RANGE
                "b" -> UserTypeKind.BASE
                else -> UserTypeKind.UNKNOWN
            }
            register(
                UserType(
                    oid, r["nspname"] ?: "public", r.getValue("typname")!!, kind,
                    labels = labels[oid].orEmpty(),
                    baseOid = r["base_oid"]?.toIntOrNull()?.takeIf { it != 0 },
                    arrayOid = r["array_oid"]?.toIntOrNull()?.takeIf { it != 0 },
                )
            )
        }
    }

    fun get(oid: Int): UserType? = byOid[oid]

    val types: Collection<UserType> get() = byOid.values

    /** A user type's array element (`_mood` -> `mood`), or null. */
    fun elementOf(arrayOid: Int): Int? = arrayElement[arrayOid]

    /** A user-defined range's subtype, or null. */
    fun subtypeOf(rangeOid: Int): Int? = byOid[rangeOid]?.takeIf { it.kind == UserTypeKind.RANGE }?.baseOid

    /**
     * The built-in type a value of [oid] is represented as: a domain's base (through domains over
     * domains), otherwise [oid] itself.
     */
    fun representation(oid: Int): Int {
        var current = oid
        val seen = HashSet<Int>()
        while (true) {
            val t = byOid[current] ?: return current
            if (t.kind != UserTypeKind.DOMAIN || t.baseOid == null || !seen.add(current)) return current
            current = t.baseOid
        }
    }

    /** The type's name for people: `app.mood`, `app.mood[]`, or the catalogue's name for built-ins. */
    fun displayName(oid: Int, typmod: Int = -1): String {
        byOid[oid]?.let { return it.qualifiedName }
        arrayElement[oid]?.let { e -> return displayName(e) + "[]" }
        return if (PgTypeCatalog.byOid(oid) != null) TypeModifiers.format(oid, typmod) else "oid:$oid"
    }

    /** An enum label as an [EnumValue], or null when [oid] is not a known enum. */
    fun enumValue(oid: Int, label: String): EnumValue? {
        val t = byOid[oid]?.takeIf { it.kind == UserTypeKind.ENUM } ?: return null
        val i = t.labels.indexOf(label)
        return EnumValue(t.qualifiedName, label, if (i >= 0) i else null)
    }

    companion object {
        /** Every type of the database outside the server's own schemas, with domain and array links. */
        const val TYPE_QUERY: String =
            "SELECT t.oid::text AS oid, n.nspname, t.typname, t.typtype::text AS typtype, " +
                "CASE t.typtype WHEN 'd' THEN t.typbasetype WHEN 'r' THEN r.rngsubtype END::text AS base_oid, " +
                "t.typarray::text AS array_oid " +
                "FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace " +
                "LEFT JOIN pg_range r ON r.rngtypid = t.oid " +
                "WHERE t.oid >= 16384 AND t.typelem = 0 AND n.nspname NOT IN ('pg_catalog', 'information_schema') " +
                "AND t.typtype IN ('e', 'd', 'r', 'b') ORDER BY t.oid"

        /** Every enum label, in each enum's sort order. */
        const val ENUM_QUERY: String =
            "SELECT e.enumtypid::text AS oid, e.enumlabel AS label FROM pg_enum e ORDER BY e.enumtypid, e.enumsortorder"
    }
}
