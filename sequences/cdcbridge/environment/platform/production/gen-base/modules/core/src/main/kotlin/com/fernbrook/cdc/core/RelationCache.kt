package com.fernbrook.cdc.core

import org.slf4j.LoggerFactory

/**
 * Relations by id, as the stream last described them. The source sends a Relation message before
 * the first change of a table in a session and again whenever the table's columns change, so the
 * cache always holds the shape the next change was written with.
 */
class RelationCache {
    private val log = LoggerFactory.getLogger(RelationCache::class.java)
    private val byId = HashMap<Int, RelationMessage>()

    fun put(relation: RelationMessage) {
        val previous = byId.put(relation.relationId, relation)
        if (previous != null && previous.columns != relation.columns) {
            log.info("relation {} changed shape: {} columns, was {}", relation.qualifiedName,
                relation.columns.size, previous.columns.size)
        }
    }

    operator fun get(id: Int): RelationMessage =
        byId[id] ?: throw IllegalStateException("change for relation $id before its Relation message")

    fun all(): Collection<RelationMessage> = byId.values
}

/** Turns tuples into column maps through the codec table. */
object TupleDecoder {
    /**
     * Column name to typed value. A cell the source did not resend (an unchanged TOASTed value)
     * has no text to decode and comes out as null.
     */
    fun decode(relation: RelationMessage, tuple: TupleData): Map<String, Any?> {
        require(tuple.cells.size == relation.columns.size) {
            "${relation.qualifiedName}: tuple has ${tuple.cells.size} cells, relation has ${relation.columns.size} columns"
        }
        val out = LinkedHashMap<String, Any?>(relation.columns.size)
        for ((i, column) in relation.columns.withIndex()) {
            out[column.name] = when (val cell = tuple.cells[i]) {
                Cell.Null -> null
                Cell.Unchanged -> null
                is Cell.Text -> Codecs.decode(column.typeOid, column.typmod, cell.text)
                is Cell.Binary -> cell.bytes
            }
        }
        return out
    }
}
