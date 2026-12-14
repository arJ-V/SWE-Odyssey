package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.SourceTransaction
import com.fernbrook.cdc.core.TransactionAssembler

/** One row of `pg_logical_slot_peek_binary_changes`. */
data class PeekedMessage(val lsn: Lsn, val xid: Long, val data: ByteArray)

/**
 * Reads a pgoutput slot's pending changes with the SQL peek function, which never moves the slot
 * (`pg_logical_slot_get_binary_changes` would). The slot must not be in use by a stream.
 */
class SlotPeek(private val source: Source) {
    fun peek(slot: String, publication: String, upto: Lsn? = null, limit: Int? = null): List<PeekedMessage> =
        source.use { c ->
            c.prepareStatement(
                "SELECT lsn::text, xid::text, data FROM pg_logical_slot_peek_binary_changes(?, ?::pg_lsn, ?, " +
                    "'proto_version', '1', 'publication_names', ?)"
            ).use { st ->
                st.setString(1, slot)
                st.setString(2, upto?.toString())
                if (limit == null) st.setNull(3, java.sql.Types.INTEGER) else st.setInt(3, limit)
                st.setString(4, publication)
                st.executeQuery().use { rs ->
                    val out = ArrayList<PeekedMessage>()
                    while (rs.next()) out += PeekedMessage(Lsn.parse(rs.getString(1)), rs.getString(2).toLong(), rs.getBytes(3))
                    out
                }
            }
        }

    /** The slot's pending transactions up to [upto], decoded. */
    fun transactions(slot: String, publication: String, upto: Lsn? = null): List<SourceTransaction> {
        val assembler = TransactionAssembler()
        return peek(slot, publication, upto).mapNotNull { assembler.accept(PgOutputDecoder.decode(it.data)) }
    }
}
