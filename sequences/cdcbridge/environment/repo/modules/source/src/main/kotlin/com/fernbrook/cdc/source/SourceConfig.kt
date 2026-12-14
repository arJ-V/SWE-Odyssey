package com.fernbrook.cdc.source

import java.nio.file.Files
import java.nio.file.Path
import java.util.Properties

/**
 * Where the source is and which slot and publication the bridge reads. Connection settings come
 * from the standard libpq variables (PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD or
 * PGPASSFILE); the slot and publication from `deploy/bridge.env`, overridable by the environment.
 */
data class SourceConfig(
    val host: String,
    val port: Int,
    val database: String,
    val user: String,
    val password: String?,
    val slot: String,
    val publication: String,
    val batchTxns: Int,
    val batchChanges: Int,
) {
    val jdbcUrl: String get() = "jdbc:postgresql://$host:$port/$database"

    fun forDatabase(name: String, slot: String = this.slot): SourceConfig = copy(database = name, slot = slot)

    fun withUser(user: String, password: String?): SourceConfig = copy(user = user, password = password)

    companion object {
        fun load(repoRoot: Path, env: Map<String, String> = System.getenv()): SourceConfig {
            val file = BridgeEnv.read(repoRoot.resolve("deploy/bridge.env"))
            fun setting(key: String, default: String): String = env[key] ?: file[key] ?: default
            val host = env["PGHOST"] ?: "localhost"
            val port = (env["PGPORT"] ?: "5432").toInt()
            val database = env["PGDATABASE"] ?: "shop"
            val user = env["PGUSER"] ?: "cdc_builder"
            val password = env["PGPASSWORD"] ?: PgPass.lookup(env["PGPASSFILE"], host, port, database, user)
            return SourceConfig(
                host, port, database, user, password,
                slot = setting("CDC_SLOT", "cdcbridge_main"),
                publication = setting("CDC_PUBLICATION", "cdc_main"),
                batchTxns = setting("CDC_BATCH_TXNS", "50").toInt(),
                batchChanges = setting("CDC_BATCH_CHANGES", "5000").toInt(),
            )
        }
    }
}

/** `KEY=VALUE` lines; `#` comments. */
object BridgeEnv {
    fun read(path: Path): Map<String, String> {
        if (!Files.isRegularFile(path)) return emptyMap()
        return Files.readAllLines(path).mapNotNull { line ->
            val t = line.trim()
            if (t.isEmpty() || t.startsWith("#") || !t.contains('=')) null
            else t.substringBefore('=').trim() to t.substringAfter('=').trim()
        }.toMap()
    }
}

/** The password file format libpq reads (`host:port:database:user:password`). */
object PgPass {
    fun lookup(file: String?, host: String, port: Int, database: String, user: String): String? {
        val path = file?.let { Path.of(it) } ?: return null
        if (!Files.isReadable(path)) return null
        for (line in Files.readAllLines(path)) {
            if (line.isBlank() || line.startsWith("#")) continue
            val f = line.split(':')
            if (f.size < 5) continue
            fun m(pattern: String, value: String) = pattern == "*" || pattern == value
            if (m(f[0], host) && m(f[1], port.toString()) && m(f[2], database) && m(f[3], user)) {
                return f.subList(4, f.size).joinToString(":")
            }
        }
        return null
    }
}

internal fun SourceConfig.connectionProperties(applicationName: String): Properties = Properties().apply {
    setProperty("user", user)
    password?.let { setProperty("password", it) }
    setProperty("ApplicationName", applicationName)
    setProperty("sslmode", "disable")
    setProperty("connectTimeout", "10")
}
