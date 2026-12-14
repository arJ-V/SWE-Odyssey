package com.fernbrook.cdc.core

/**
 * Replication origins of the transactions a stream delivers. When a transaction was itself applied
 * by a logical replication worker (or any session that called `pg_replication_origin_session_setup`),
 * pgoutput sends an Origin message after its Begin, naming the origin and the commit position at
 * that origin. Locally committed transactions have none.
 *
 * The bridge applies every transaction whatever its origin (pgoutput's `origin` option, which
 * would filter at the source, is not set); this tracker only records them, so a trace or a report
 * can say which transactions came from elsewhere.
 */
class OriginTracker {
    /** The origin of one transaction: its name and the position it committed at, at the origin. */
    data class TransactionOrigin(val name: String, val originLsn: Lsn)

    private var inTransaction = false
    private var current: TransactionOrigin? = null
    private val counts = LinkedHashMap<String, Int>()
    private var local = 0

    /** Feed every message in stream order. */
    fun accept(message: PgMessage) {
        when (message) {
            is BeginMessage -> { inTransaction = true; current = null }
            is OriginMessage -> {
                check(inTransaction) { "Origin message outside a transaction" }
                check(current == null) { "second Origin message in one transaction" }
                current = TransactionOrigin(message.name, message.lsn)
            }
            is CommitMessage -> {
                val o = current
                if (o == null) local++ else counts.merge(o.name, 1, Int::plus)
                inTransaction = false
            }
            else -> Unit
        }
    }

    /** The origin of the transaction being read, or null when it is local (or none is open). */
    fun origin(): TransactionOrigin? = current

    /** Committed transactions per origin name. */
    fun byOrigin(): Map<String, Int> = counts.toMap()

    /** Committed transactions without an origin. */
    val localTransactions: Int get() = local
}
