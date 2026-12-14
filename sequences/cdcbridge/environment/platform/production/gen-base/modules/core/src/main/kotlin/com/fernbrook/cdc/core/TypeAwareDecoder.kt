package com.fernbrook.cdc.core

/**
 * Decodes a column's text by its type, for reading and inspection: the codec table first, then
 * the types the codec table keeps as text (arrays of other element types, ranges, multiranges,
 * intervals, money, network addresses, the shop's enums and domains).
 *
 * The bridge's own path is the codec table alone ([Codecs], through [TupleDecoder]): what the
 * warehouse stores never comes from here, and a type the codec table learns takes precedence here
 * at once. Callers are diagnostics ([MessageTrace]) and reports that describe source values.
 */
object TypeAwareDecoder {
    /** What decoding a type here gives, for reports: the codec table, a decoder of this file, or text. */
    enum class Route { CODEC_TABLE, ARRAY, RANGE, MULTIRANGE, INTERVAL, MONEY, NETWORK, ENUM, TEXT }

    /** Decodes [text] of type [typeOid]; null stays null. Errors name the type and the text. */
    fun decode(typeOid: Int, typmod: Int, text: String?, types: TypeRegistry? = null, money: MoneyCodec = DEFAULT_MONEY): Any? {
        if (text == null) return null
        val oid = types?.representation(typeOid) ?: typeOid
        return try {
            when (route(oid, types)) {
                Route.CODEC_TABLE -> Codecs.decode(oid, typmod, text)
                Route.ARRAY -> TypedArrayCodec.decode(oid, typmod, text, types)
                Route.RANGE -> RangeCodec.decode(oid, text, types)
                Route.MULTIRANGE -> RangeCodec.decodeMulti(oid, text, types)
                Route.INTERVAL -> IntervalCodec.decode(text)
                Route.MONEY -> money.decode(text)
                Route.NETWORK -> when (oid) {
                    INET -> NetworkCodecs.inet(text)
                    CIDR -> NetworkCodecs.cidr(text)
                    MACADDR -> NetworkCodecs.macaddr(text)
                    else -> NetworkCodecs.macaddr8(text)
                }
                Route.ENUM -> types?.enumValue(oid, text) ?: text
                Route.TEXT -> text
            }
        } catch (e: IllegalArgumentException) {
            if (e.message?.startsWith("cannot decode") == true) throw e
            throw IllegalArgumentException("cannot decode '${text.take(40)}' as ${types?.displayName(typeOid) ?: PgTypeCatalog.name(typeOid)}: ${e.message}", e)
        }
    }

    /** How [typeOid] is decoded here. Domains are routed by their base type. */
    fun route(typeOid: Int, types: TypeRegistry? = null): Route {
        val oid = types?.representation(typeOid) ?: typeOid
        if (Codecs.knows(oid)) return Route.CODEC_TABLE
        val info = PgTypeCatalog.byOid(oid)
        return when {
            info?.isArray == true || types?.elementOf(oid) != null -> Route.ARRAY
            info?.isMultirange == true -> Route.MULTIRANGE
            info?.isRange == true || types?.subtypeOf(oid) != null -> Route.RANGE
            oid == PgTypes.INTERVAL -> Route.INTERVAL
            oid == MONEY -> Route.MONEY
            oid == INET || oid == CIDR || oid == MACADDR || oid == MACADDR8 -> Route.NETWORK
            types?.get(oid)?.kind == UserTypeKind.ENUM -> Route.ENUM
            else -> Route.TEXT
        }
    }

    private const val MONEY = 790
    private const val INET = 869
    private const val CIDR = 650
    private const val MACADDR = 829
    private const val MACADDR8 = 774
    private val DEFAULT_MONEY = MoneyCodec()
}

/**
 * Values as text for people: decimals in plain notation, bytes as `\x..`, timestamps in ISO 8601,
 * arrays and ranges in Postgres's own text forms. Used by [MessageTrace] and reports; the
 * warehouse never stores this text.
 */
object ValueText {
    fun render(value: Any?, maxWidth: Int = Int.MAX_VALUE): String {
        val s = when (value) {
            null -> "null"
            is String -> value
            is java.math.BigDecimal -> value.toPlainString()
            is ByteArray -> "\\x" + value.joinToString("") { "%02x".format(it.toInt() and 0xFF) }
            is PgArray<*> -> ArrayText.format(value.map { e -> e?.let { render(it) } })
            is PgRange<*> -> RangeCodec.format(value)
            is List<*> -> value.joinToString(",", "{", "}") { render(it) }
            else -> value.toString()
        }
        return if (s.length <= maxWidth) s else s.take((maxWidth - 3).coerceAtLeast(0)) + "..."
    }

    /** A value for a single-line listing: strings quoted, so `''` and `null` read differently. */
    fun quoted(value: Any?, maxWidth: Int = Int.MAX_VALUE): String = when (value) {
        null -> "null"
        is String -> "'" + render(value.replace("'", "''").replace("\n", "\\n"), maxWidth) + "'"
        else -> render(value, maxWidth)
    }
}
