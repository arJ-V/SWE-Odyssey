package com.fernbrook.cdc.core

import java.time.Instant

enum class ChangeOp(val code: String) {
    INSERT("i"), UPDATE("u"), DELETE("d"), TRUNCATE("t"),
    /** A row read from the source by bootstrap or resync, not received from the stream. */
    SNAPSHOT("r");

    companion object {
        fun ofCode(code: String): ChangeOp = entries.first { it.code == code }
    }
}

/**
 * One decoded change of a source row. Values are typed by [Codecs]. [newValues] is null for
 * deletes; [oldValues] holds what the source sent as the old tuple (identity columns, or the
 * whole row under REPLICA IDENTITY FULL), or null. [seq] is the change's position in its
 * transaction, from 0.
 */
data class SourceChange(
    val relation: RelationMessage,
    val op: ChangeOp,
    val newValues: Map<String, Any?>?,
    val oldValues: Map<String, Any?>?,
    val seq: Int,
) {
    val table: String get() = relation.qualifiedName
}

/** A committed source transaction, in commit order. Its position is [endLsn]. */
data class SourceTransaction(
    val xid: Int,
    val commitLsn: Lsn,
    val endLsn: Lsn,
    val commitTime: Instant,
    val changes: List<SourceChange>,
)
