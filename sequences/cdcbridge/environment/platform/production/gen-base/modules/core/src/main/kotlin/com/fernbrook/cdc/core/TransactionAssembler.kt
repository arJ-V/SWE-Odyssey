package com.fernbrook.cdc.core

/**
 * Builds [SourceTransaction]s from a message sequence: Begin, Relation and change messages, then
 * Commit. Feed every message in stream order; [accept] returns a transaction at its Commit.
 */
class TransactionAssembler(val relations: RelationCache = RelationCache()) {
    private var begin: BeginMessage? = null
    private val changes = ArrayList<SourceChange>()

    val inTransaction: Boolean get() = begin != null

    fun accept(message: PgMessage): SourceTransaction? {
        when (message) {
            is BeginMessage -> {
                check(begin == null) { "Begin inside a transaction" }
                begin = message
                changes.clear()
            }
            is RelationMessage -> relations.put(message)
            is InsertMessage -> add(message.relationId, ChangeOp.INSERT, message.newTuple, null)
            is UpdateMessage -> add(message.relationId, ChangeOp.UPDATE, message.newTuple, message.oldTuple)
            is DeleteMessage -> add(message.relationId, ChangeOp.DELETE, null, message.oldTuple)
            is TruncateMessage -> for (id in message.relationIds) {
                changes += SourceChange(relations[id], ChangeOp.TRUNCATE, null, null, changes.size)
            }
            is CommitMessage -> {
                val b = checkNotNull(begin) { "Commit outside a transaction" }
                begin = null
                return SourceTransaction(b.xid, message.commitLsn, message.endLsn, message.commitTime, changes.toList())
            }
            is OriginMessage, is TypeMessage -> Unit
        }
        return null
    }

    private fun add(relationId: Int, op: ChangeOp, newTuple: TupleData?, oldTuple: TupleData?) {
        checkNotNull(begin) { "change outside a transaction" }
        val relation = relations[relationId]
        changes += SourceChange(
            relation, op,
            newTuple?.let { TupleDecoder.decode(relation, it) },
            oldTuple?.let { TupleDecoder.decode(relation, it) },
            changes.size,
        )
    }
}
