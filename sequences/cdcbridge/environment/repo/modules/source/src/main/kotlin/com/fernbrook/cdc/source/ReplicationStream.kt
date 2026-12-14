package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn
import org.postgresql.PGConnection
import org.postgresql.replication.LogSequenceNumber
import org.postgresql.replication.PGReplicationStream
import java.nio.ByteBuffer
import java.sql.Connection
import java.util.concurrent.TimeUnit

/**
 * The bridge's logical replication stream (pgoutput, protocol 1). Reading only: what the source
 * is told about positions is the confirmer's business (ADR 0003), through [pg].
 */
class ReplicationStream private constructor(
    private val connection: Connection,
    val pg: PGReplicationStream,
    val slot: String,
) : AutoCloseable {

    /** The next message and its WAL position, or null when nothing is pending right now. */
    fun readPending(): Pair<Lsn, ByteBuffer>? {
        val buffer = pg.readPending() ?: return null
        return Lsn(pg.lastReceiveLSN.asLong()) to buffer
    }

    /** The furthest position the source has told us about, data or keepalive. */
    val lastReceived: Lsn get() = Lsn(pg.lastReceiveLSN.asLong())

    override fun close() {
        runCatching { if (!pg.isClosed) pg.close() }
        runCatching { connection.close() }
    }

    companion object {
        fun open(source: Source, slot: String, publication: String, start: Lsn? = null,
                 applicationName: String = "cdcbridge"): ReplicationStream {
            val connection = source.replicationConnection(applicationName)
            try {
                val builder = connection.unwrap(PGConnection::class.java).replicationAPI
                    .replicationStream()
                    .logical()
                    .withSlotName(slot)
                    .withSlotOption("proto_version", 1)
                    .withSlotOption("publication_names", publication)
                    .withStatusInterval(10, TimeUnit.SECONDS)
                if (start != null) builder.withStartPosition(LogSequenceNumber.valueOf(start.value))
                return ReplicationStream(connection, builder.start(), slot)
            } catch (e: Exception) {
                connection.close()
                throw e
            }
        }
    }
}
