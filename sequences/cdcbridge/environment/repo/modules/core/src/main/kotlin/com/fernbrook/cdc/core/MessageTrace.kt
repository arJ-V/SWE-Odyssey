package com.fernbrook.cdc.core

/**
 * A readable trace of pgoutput messages, one line per message, for diagnosing a stream or a peeked
 * slot: positions, transactions with their origins, relations with their column types, and row
 * changes with their values.
 *
 * Row values come from [TupleDecoder], the same decoding the bridge applies, so a trace shows what
 * the bridge would have made of each change; values of types the codec table keeps as text are
 * then shown decoded by type ([TypeAwareDecoder]). Type messages feed [types]; a message that is
 * not pgoutput protocol 1 gives a line saying where its layout breaks ([PgOutputLayout]) instead
 * of an exception, so one bad message does not hide the rest.
 */
class MessageTrace(
    val types: TypeRegistry = TypeRegistry(),
    private val maxValueWidth: Int = 48,
    private val maxColumns: Int = 12,
) {
    private val relations = RelationCache()
    private val origins = OriginTracker()
    private var transactions = 0
    private var changes = 0
    private var undecodable = 0

    /** One message at [lsn]; returns its line. */
    fun accept(lsn: Lsn, bytes: ByteArray): String {
        val message = try {
            PgOutputDecoder.decode(bytes)
        } catch (e: PgOutputFormatException) {
            undecodable++
            return "$lsn  ?  ${PgOutputLayout.explain(bytes)}"
        }
        origins.accept(message)
        return "$lsn  " + describe(message)
    }

    /** A summary line: transactions, changes, origins and undecodable messages seen so far. */
    fun summary(): String = buildString {
        append("$transactions transaction(s), $changes change(s)")
        val byOrigin = origins.byOrigin()
        if (byOrigin.isNotEmpty()) append("; from origins: ").append(byOrigin.entries.joinToString(", ") { "${it.key} ${it.value}" })
        if (undecodable > 0) append("; $undecodable message(s) not pgoutput protocol 1")
    }

    private fun describe(message: PgMessage): String = when (message) {
        is BeginMessage -> "BEGIN xid ${message.xid}, commits at ${message.finalLsn} (${message.commitTime})"
        is CommitMessage -> {
            transactions++
            "COMMIT ${message.commitLsn}, end ${message.endLsn}"
        }
        is OriginMessage -> "ORIGIN ${message.name} at ${message.lsn}"
        is TypeMessage -> {
            types.accept(message)
            "TYPE ${message.namespace}.${message.name} (oid ${message.oid})"
        }
        is RelationMessage -> {
            relations.put(message)
            val cols = message.columns.joinToString(", ") { c ->
                (if (c.key) "*" else "") + c.name + " " + types.displayName(c.typeOid, c.typmod)
            }
            "RELATION ${message.qualifiedName} (id ${message.relationId}): $cols"
        }
        is InsertMessage -> change("INSERT", message.relationId, message.newTuple, null, null)
        is UpdateMessage -> change("UPDATE", message.relationId, message.newTuple, message.oldTuple, message.oldKind)
        is DeleteMessage -> change("DELETE", message.relationId, null, message.oldTuple, message.oldKind)
        is TruncateMessage -> {
            changes += message.relationIds.size
            val names = message.relationIds.joinToString(", ") { id -> runCatching { relations[id].qualifiedName }.getOrDefault("relation $id") }
            "TRUNCATE $names" + truncateOptions(message.options)
        }
    }

    private fun change(op: String, relationId: Int, newTuple: TupleData?, oldTuple: TupleData?, oldKind: Char?): String {
        changes++
        val relation = try {
            relations[relationId]
        } catch (e: IllegalStateException) {
            return "$op relation $relationId: no Relation message seen for it in this trace"
        }
        return buildString {
            append(op).append(' ').append(relation.qualifiedName)
            origins.origin()?.let { append(" [origin ").append(it.name).append(']') }
            newTuple?.let { append(' ').append(values(relation, it)) }
            if (oldTuple != null) {
                append(if (oldKind == 'K') " old key " else " old row ")
                append(values(relation, oldTuple))
            }
        }
    }

    private fun values(relation: RelationMessage, tuple: TupleData): String {
        val decoded = try {
            TupleDecoder.decode(relation, tuple)
        } catch (e: IllegalArgumentException) {
            return "(${e.message})"
        }
        val shown = relation.columns.take(maxColumns).joinToString(", ", "{", "") { c ->
            "${c.name}=${ValueText.quoted(enrich(c, decoded[c.name]), maxValueWidth)}"
        }
        val more = relation.columns.size - maxColumns
        return shown + (if (more > 0) ", ... $more more}" else "}")
    }

    /** A value the codec table kept as text, decoded by its type for display; anything else as is. */
    private fun enrich(column: RelationColumn, value: Any?): Any? {
        if (value !is String) return value
        val route = TypeAwareDecoder.route(column.typeOid, types)
        if (route == TypeAwareDecoder.Route.CODEC_TABLE || route == TypeAwareDecoder.Route.TEXT) return value
        return runCatching { TypeAwareDecoder.decode(column.typeOid, column.typmod, value, types) }.getOrDefault(value)
    }

    private fun truncateOptions(options: Int): String {
        val names = buildList {
            if ((options and 1) != 0) add("cascade")
            if ((options and 2) != 0) add("restart identity")
        }
        return if (names.isEmpty()) "" else " (${names.joinToString(", ")})"
    }
}
