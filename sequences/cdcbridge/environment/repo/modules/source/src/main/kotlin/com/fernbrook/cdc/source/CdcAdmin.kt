package com.fernbrook.cdc.source

import java.sql.Connection
import java.sql.SQLException

/**
 * The DBA-approved interface to the shop's publication and replica identities (ADR 0007). The
 * data team changes the source only through these functions; each refuses what the DBAs did not
 * approve, with the source's own error.
 */
class CdcAdmin(private val connection: Connection) {
    fun addTable(table: String) = call("SELECT cdc_admin.add_table(?::regclass)", table)
    fun dropTable(table: String) = call("SELECT cdc_admin.drop_table(?::regclass)", table)
    fun setPublish(ops: String) = call("SELECT cdc_admin.set_publish(?)", ops)
    fun setPartitionRoot(on: Boolean) = call("SELECT cdc_admin.set_partition_root(?)", on)

    /** [identity] is `default` or `index <name>` (REPLICA IDENTITY USING INDEX). */
    fun setReplicaIdentity(table: String, identity: String) =
        call("SELECT cdc_admin.set_replica_identity(?::regclass, ?)", table, identity)

    private fun call(sql: String, vararg params: Any?) {
        try {
            connection.prepareStatement(sql).use { st ->
                params.forEachIndexed { i, p -> st.setObject(i + 1, p) }
                st.execute()
            }
        } catch (e: SQLException) {
            throw SourceOpException("${e.sqlState ?: "?"} ${e.message?.lineSequence()?.first()}")
        }
    }
}

class SourceOpException(message: String) : RuntimeException(message)
