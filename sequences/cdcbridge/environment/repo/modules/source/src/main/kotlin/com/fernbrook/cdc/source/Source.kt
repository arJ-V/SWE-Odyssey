package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn
import java.sql.Connection
import java.sql.DriverManager

/** Connections to the source database. */
class Source(val config: SourceConfig) {
    fun connect(applicationName: String = "cdcctl"): Connection =
        DriverManager.getConnection(config.jdbcUrl, config.connectionProperties(applicationName)).also {
            it.autoCommit = true
        }

    /** A logical replication connection (walsender), for the stream only. */
    fun replicationConnection(applicationName: String = "cdcbridge"): Connection {
        val props = config.connectionProperties(applicationName).apply {
            setProperty("replication", "database")
            setProperty("preferQueryMode", "simple")
            setProperty("assumeMinServerVersion", "16")
        }
        return DriverManager.getConnection(config.jdbcUrl, props)
    }

    fun <T> use(block: (Connection) -> T): T = connect().use(block)

    fun currentWalLsn(): Lsn = use { c ->
        c.createStatement().use { s -> s.executeQuery("SELECT pg_current_wal_lsn()::text").use { r -> r.next(); Lsn.parse(r.getString(1)) } }
    }

    fun systemIdentifier(): String = use { c ->
        c.createStatement().use { s ->
            s.executeQuery("SELECT system_identifier::text FROM pg_control_system()").use { r -> r.next(); r.getString(1) }
        }
    }
}

/** Runs [sql] and returns every row as a column-name map of text values. */
fun Connection.rows(sql: String, vararg params: Any?): List<Map<String, String?>> =
    prepareStatement(sql).use { st ->
        params.forEachIndexed { i, p -> st.setObject(i + 1, p) }
        st.executeQuery().use { rs ->
            val md = rs.metaData
            val out = ArrayList<Map<String, String?>>()
            while (rs.next()) {
                out += (1..md.columnCount).associate { md.getColumnLabel(it) to rs.getString(it) }
            }
            out
        }
    }

fun Connection.execute(sql: String, vararg params: Any?): Int =
    prepareStatement(sql).use { st ->
        params.forEachIndexed { i, p -> st.setObject(i + 1, p) }
        st.executeUpdate()
    }
