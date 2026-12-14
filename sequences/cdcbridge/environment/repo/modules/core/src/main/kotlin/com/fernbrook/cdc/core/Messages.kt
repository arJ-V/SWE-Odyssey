package com.fernbrook.cdc.core

import java.time.Instant

/**
 * pgoutput protocol version 1, as decoded by [PgOutputDecoder]. Only the messages the bridge
 * needs; Origin and Type messages are decoded and ignored by the pipeline.
 */
sealed interface PgMessage

data class BeginMessage(val finalLsn: Lsn, val commitTime: Instant, val xid: Int) : PgMessage

data class CommitMessage(val flags: Int, val commitLsn: Lsn, val endLsn: Lsn, val commitTime: Instant) : PgMessage

data class OriginMessage(val lsn: Lsn, val name: String) : PgMessage

data class TypeMessage(val oid: Int, val namespace: String, val name: String) : PgMessage

/** One column of a Relation message. [key] is set for the columns of the replica identity. */
data class RelationColumn(val key: Boolean, val name: String, val typeOid: Int, val typmod: Int)

/**
 * The shape of a published table as the source sends it before the first change that uses it,
 * and again after every change of its columns. [replicaIdentity] is `d` (default: the primary
 * key), `n` (nothing), `f` (full) or `i` (index).
 */
data class RelationMessage(
    val relationId: Int,
    val namespace: String,
    val name: String,
    val replicaIdentity: Char,
    val columns: List<RelationColumn>,
) : PgMessage {
    val qualifiedName: String get() = "$namespace.$name"
    val identityColumns: List<String> get() = columns.filter { it.key }.map { it.name }
}

/** A tuple's cell: SQL NULL, a TOASTed value the source did not resend, or the value's text. */
sealed interface Cell {
    data object Null : Cell
    data object Unchanged : Cell
    data class Text(val text: String) : Cell
    data class Binary(val bytes: ByteArray) : Cell {
        override fun equals(other: Any?): Boolean = other is Binary && bytes.contentEquals(other.bytes)
        override fun hashCode(): Int = bytes.contentHashCode()
    }
}

data class TupleData(val cells: List<Cell>)

data class InsertMessage(val relationId: Int, val newTuple: TupleData) : PgMessage

/**
 * [oldKind] is `K` when [oldTuple] holds the identity columns only (an UPDATE that changed the key
 * under DEFAULT or USING INDEX), `O` when it holds the whole old row (REPLICA IDENTITY FULL), and
 * null when the source sent no old tuple.
 */
data class UpdateMessage(val relationId: Int, val oldKind: Char?, val oldTuple: TupleData?, val newTuple: TupleData) : PgMessage

data class DeleteMessage(val relationId: Int, val oldKind: Char, val oldTuple: TupleData) : PgMessage

data class TruncateMessage(val options: Int, val relationIds: List<Int>) : PgMessage
