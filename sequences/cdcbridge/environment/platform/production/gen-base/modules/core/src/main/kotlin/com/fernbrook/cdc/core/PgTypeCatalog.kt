package com.fernbrook.cdc.core

/**
 * `pg_type.typcategory`: what kind of value a type holds. The planner uses it for implicit casts;
 * we use it to say how a type is decoded and what the warehouse can do with it.
 */
enum class TypeCategory(val code: Char, val label: String) {
    ARRAY('A', "array"),
    BOOLEAN('B', "boolean"),
    COMPOSITE('C', "composite"),
    DATETIME('D', "date/time"),
    ENUM('E', "enum"),
    GEOMETRIC('G', "geometric"),
    NETWORK('I', "network address"),
    NUMERIC('N', "numeric"),
    PSEUDO('P', "pseudo-type"),
    RANGE('R', "range"),
    STRING('S', "string"),
    TIMESPAN('T', "timespan"),
    USER('U', "user-defined"),
    BITSTRING('V', "bit string"),
    UNKNOWN('X', "unknown");

    companion object {
        fun ofCode(code: Char): TypeCategory = entries.firstOrNull { it.code == code } ?: UNKNOWN
    }
}

/**
 * One type as `pg_type` describes it. [name] is what `format_type` prints without a modifier
 * (`character varying`), [typname] is the catalog's own name (`varchar`). [length] is `typlen`:
 * a byte count for fixed-size types, -1 for varlena. Arrays have an [elementOid]; ranges and
 * multiranges a [subtypeOid]; a multirange also names its [rangeOid].
 */
data class PgTypeInfo(
    val oid: Int,
    val typname: String,
    val name: String,
    val category: TypeCategory,
    val length: Int,
    val arrayOid: Int? = null,
    val elementOid: Int? = null,
    val subtypeOid: Int? = null,
    val rangeOid: Int? = null,
    val delimiter: Char = ',',
) {
    val isArray: Boolean get() = elementOid != null
    val isRange: Boolean get() = subtypeOid != null && rangeOid == null
    val isMultirange: Boolean get() = rangeOid != null
    val isVarlena: Boolean get() = length == -1
}

/**
 * The built-in types of Postgres 16, by OID. The OIDs of built-in types are fixed by the server's
 * catalog (`pg_type.dat`) and never change between releases, so they can be compiled in; types the
 * shop defines itself (enums, domains) have OIDs that differ between clusters and are learned at
 * run time ([TypeRegistry]).
 *
 * [PgTypes] names the types the codec table decodes; this catalogue knows every built-in type, so
 * that a column of a type the codec table keeps as text can still be named, classified and, for
 * inspection, decoded ([TypeAwareDecoder]).
 */
object PgTypeCatalog {
    private val scalars: List<PgTypeInfo> = listOf(
        scalar(16, "bool", "boolean", TypeCategory.BOOLEAN, 1, 1000),
        scalar(17, "bytea", "bytea", TypeCategory.USER, -1, 1001),
        scalar(18, "char", "\"char\"", TypeCategory.STRING, 1, 1002),
        scalar(19, "name", "name", TypeCategory.STRING, 64, 1003),
        scalar(20, "int8", "bigint", TypeCategory.NUMERIC, 8, 1016),
        scalar(21, "int2", "smallint", TypeCategory.NUMERIC, 2, 1005),
        scalar(23, "int4", "integer", TypeCategory.NUMERIC, 4, 1007),
        scalar(24, "regproc", "regproc", TypeCategory.NUMERIC, 4, 1008),
        scalar(25, "text", "text", TypeCategory.STRING, -1, 1009),
        scalar(26, "oid", "oid", TypeCategory.NUMERIC, 4, 1028),
        scalar(27, "tid", "tid", TypeCategory.USER, 6, 1010),
        scalar(28, "xid", "xid", TypeCategory.USER, 4, 1011),
        scalar(29, "cid", "cid", TypeCategory.USER, 4, 1012),
        scalar(114, "json", "json", TypeCategory.USER, -1, 199),
        scalar(142, "xml", "xml", TypeCategory.USER, -1, 143),
        scalar(600, "point", "point", TypeCategory.GEOMETRIC, 16, 1017),
        scalar(601, "lseg", "lseg", TypeCategory.GEOMETRIC, 32, 1018),
        scalar(602, "path", "path", TypeCategory.GEOMETRIC, -1, 1019),
        scalar(603, "box", "box", TypeCategory.GEOMETRIC, 32, 1020, delimiter = ';'),
        scalar(604, "polygon", "polygon", TypeCategory.GEOMETRIC, -1, 1027),
        scalar(628, "line", "line", TypeCategory.GEOMETRIC, 24, 629),
        scalar(650, "cidr", "cidr", TypeCategory.NETWORK, -1, 651),
        scalar(700, "float4", "real", TypeCategory.NUMERIC, 4, 1021),
        scalar(701, "float8", "double precision", TypeCategory.NUMERIC, 8, 1022),
        scalar(718, "circle", "circle", TypeCategory.GEOMETRIC, 24, 719),
        scalar(774, "macaddr8", "macaddr8", TypeCategory.USER, 8, 775),
        scalar(790, "money", "money", TypeCategory.NUMERIC, 8, 791),
        scalar(829, "macaddr", "macaddr", TypeCategory.USER, 6, 1040),
        scalar(869, "inet", "inet", TypeCategory.NETWORK, -1, 1041),
        scalar(1042, "bpchar", "character", TypeCategory.STRING, -1, 1014),
        scalar(1043, "varchar", "character varying", TypeCategory.STRING, -1, 1015),
        scalar(1082, "date", "date", TypeCategory.DATETIME, 4, 1182),
        scalar(1083, "time", "time without time zone", TypeCategory.DATETIME, 8, 1183),
        scalar(1114, "timestamp", "timestamp without time zone", TypeCategory.DATETIME, 8, 1115),
        scalar(1184, "timestamptz", "timestamp with time zone", TypeCategory.DATETIME, 8, 1185),
        scalar(1186, "interval", "interval", TypeCategory.TIMESPAN, 16, 1187),
        scalar(1266, "timetz", "time with time zone", TypeCategory.DATETIME, 12, 1270),
        scalar(1560, "bit", "bit", TypeCategory.BITSTRING, -1, 1561),
        scalar(1562, "varbit", "bit varying", TypeCategory.BITSTRING, -1, 1563),
        scalar(1700, "numeric", "numeric", TypeCategory.NUMERIC, -1, 1231),
        scalar(1790, "refcursor", "refcursor", TypeCategory.USER, -1, 2201),
        scalar(2205, "regclass", "regclass", TypeCategory.NUMERIC, 4, 2210),
        scalar(2206, "regtype", "regtype", TypeCategory.NUMERIC, 4, 2211),
        scalar(2950, "uuid", "uuid", TypeCategory.USER, 16, 2951),
        scalar(3220, "pg_lsn", "pg_lsn", TypeCategory.USER, 8, 3221),
        scalar(3614, "tsvector", "tsvector", TypeCategory.USER, -1, 3643),
        scalar(3615, "tsquery", "tsquery", TypeCategory.USER, -1, 3645),
        scalar(3802, "jsonb", "jsonb", TypeCategory.USER, -1, 3807),
        scalar(4072, "jsonpath", "jsonpath", TypeCategory.USER, -1, 4073),
        scalar(5069, "xid8", "xid8", TypeCategory.USER, 8, 271),
    )

    private val ranges: List<PgTypeInfo> = listOf(
        range(3904, "int4range", 3905, subtype = 23),
        range(3906, "numrange", 3907, subtype = 1700),
        range(3908, "tsrange", 3909, subtype = 1114),
        range(3910, "tstzrange", 3911, subtype = 1184),
        range(3912, "daterange", 3913, subtype = 1082),
        range(3926, "int8range", 3927, subtype = 20),
    )

    private val multiranges: List<PgTypeInfo> = listOf(
        multirange(4451, "int4multirange", 6150, range = 3904, subtype = 23),
        multirange(4532, "nummultirange", 6151, range = 3906, subtype = 1700),
        multirange(4533, "tsmultirange", 6152, range = 3908, subtype = 1114),
        multirange(4534, "tstzmultirange", 6153, range = 3910, subtype = 1184),
        multirange(4535, "datemultirange", 6155, range = 3912, subtype = 1082),
        multirange(4536, "int8multirange", 6157, range = 3926, subtype = 20),
    )

    private val byOid: Map<Int, PgTypeInfo>
    private val byName: Map<String, PgTypeInfo>

    /** Names people and other tools use for a type, beyond `typname` and the `format_type` name. */
    private val aliases: Map<String, Int> = mapOf(
        "int" to 23, "integer" to 23, "smallint" to 21, "bigint" to 20, "serial" to 23, "bigserial" to 20,
        "real" to 700, "double precision" to 701, "float" to 701, "decimal" to 1700, "boolean" to 16,
        "character varying" to 1043, "character" to 1042, "char" to 1042, "timestamp with time zone" to 1184,
        "timestamp without time zone" to 1114, "time without time zone" to 1083, "time with time zone" to 1266,
        "bit varying" to 1562,
    )

    init {
        val all = ArrayList<PgTypeInfo>()
        for (t in scalars + ranges + multiranges) {
            all += t
            val array = t.arrayOid ?: continue
            all += PgTypeInfo(
                oid = array, typname = "_" + t.typname, name = t.name + "[]", category = TypeCategory.ARRAY,
                length = -1, elementOid = t.oid, delimiter = t.delimiter,
            )
        }
        byOid = all.associateBy { it.oid }
        val names = HashMap<String, PgTypeInfo>()
        for (t in all) {
            names.putIfAbsent(t.typname, t)
            names.putIfAbsent(t.name, t)
        }
        for ((alias, oid) in aliases) names[alias] = byOid.getValue(oid)
        byName = names
    }

    /** Every built-in type the catalogue knows, arrays included, by OID. */
    val all: Collection<PgTypeInfo> get() = byOid.values

    fun byOid(oid: Int): PgTypeInfo? = byOid[oid]

    /**
     * A type by any of its names: `varchar`, `character varying`, `int4`, `integer`, `_int4` or
     * `integer[]`. Modifiers and case are ignored (`NUMERIC(14,2)` is numeric).
     */
    fun byName(name: String): PgTypeInfo? {
        val n = name.trim().lowercase()
        byName[n]?.let { return it }
        val array = n.endsWith("[]")
        val bare = n.removeSuffix("[]").replace(Regex("\\([^)]*\\)"), "").replace(Regex("\\s+"), " ").trim()
        val base = byName[bare] ?: return null
        return if (array) base.arrayOid?.let { byOid[it] } else base
    }

    fun name(oid: Int): String = byOid[oid]?.name ?: "oid:$oid"

    fun isArray(oid: Int): Boolean = byOid[oid]?.isArray == true

    fun elementOf(arrayOid: Int): Int? = byOid[arrayOid]?.elementOid

    fun arrayOf(elementOid: Int): Int? = byOid[elementOid]?.arrayOid

    /** The subtype of a range or multirange (`numrange` -> numeric), or null. */
    fun subtypeOf(oid: Int): Int? = byOid[oid]?.subtypeOid

    fun category(oid: Int): TypeCategory = byOid[oid]?.category ?: TypeCategory.UNKNOWN

    /**
     * OIDs below 16384 (`FirstNormalObjectId`) belong to the server's own catalog; a type at or
     * above it was created in the database (an enum, a domain, an extension's type).
     */
    fun isBuiltIn(oid: Int): Boolean = oid in 1 until FIRST_NORMAL_OBJECT_ID

    const val FIRST_NORMAL_OBJECT_ID = 16384

    private fun scalar(oid: Int, typname: String, name: String, category: TypeCategory, length: Int, array: Int, delimiter: Char = ',') =
        PgTypeInfo(oid, typname, name, category, length, arrayOid = array, delimiter = delimiter)

    private fun range(oid: Int, typname: String, array: Int, subtype: Int) =
        PgTypeInfo(oid, typname, typname, TypeCategory.RANGE, -1, arrayOid = array, subtypeOid = subtype)

    private fun multirange(oid: Int, typname: String, array: Int, range: Int, subtype: Int) =
        PgTypeInfo(oid, typname, typname, TypeCategory.RANGE, -1, arrayOid = array, subtypeOid = subtype, rangeOid = range)
}
