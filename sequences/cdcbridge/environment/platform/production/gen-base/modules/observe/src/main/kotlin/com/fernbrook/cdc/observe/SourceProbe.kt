package com.fernbrook.cdc.observe

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.SlotReader
import com.fernbrook.cdc.source.SlotState
import com.fernbrook.cdc.source.rows

/**
 * What the observability tools read from the source, in one round trip: the server's current WAL
 * position, its system identifier and every replication slot. Read from catalog views only
 * (`pg_replication_slots`, `pg_current_wal_lsn()`, `pg_control_system()`), as `cdcctl lag` and
 * `source slots` read them; nothing here peeks a slot, takes one over or moves it.
 */
data class SourceView(
    val currentWal: Lsn,
    val systemIdentifier: String,
    val serverVersionNum: Int,
    val slots: List<SlotState>,
) {
    fun slot(name: String): SlotState? = slots.firstOrNull { it.name == name }
}

/** A way to take a [SourceView]; tests pass a fixed one. */
fun interface SourceProbe {
    fun read(): SourceView
}

/** The live source, on one short connection (`application_name` = `cdcctl-observe`). */
class LiveSourceProbe(private val source: Source, private val applicationName: String = "cdcctl-observe") : SourceProbe {
    override fun read(): SourceView = source.connect(applicationName).use { c ->
        val version = c.rows("SELECT current_setting('server_version_num') AS v").single()["v"]!!.toInt()
        val head = c.rows(
            "SELECT pg_current_wal_lsn()::text AS wal, (SELECT system_identifier::text FROM pg_control_system()) AS sysid",
        ).single()
        SourceView(
            currentWal = Lsn.parse(head["wal"]!!),
            systemIdentifier = head["sysid"]!!,
            serverVersionNum = version,
            slots = SlotReader.read(c, version),
        )
    }
}

/**
 * The outcome of reading one part of the state (the source, the warehouse): the value, or the
 * error that stopped it. Collectors keep going past a failed part, so a source that does not
 * answer still leaves the warehouse's figures on the page, and the failure is reported where it
 * happened instead of failing the whole scrape.
 */
sealed class Part<out T> {
    data class Ok<T>(val value: T) : Part<T>()
    data class Failed(val what: String, val message: String) : Part<Nothing>()

    fun valueOrNull(): T? = (this as? Ok<T>)?.value

    companion object {
        fun <T> of(what: String, block: () -> T): Part<T> = try {
            Ok(block())
        } catch (e: Exception) {
            Failed(what, firstLine(e))
        }

        /** The first line of an exception's message: driver errors carry a multi-line detail and hint. */
        fun firstLine(e: Throwable): String =
            (e.message ?: e.javaClass.simpleName).lineSequence().firstOrNull()?.trim().orEmpty().ifEmpty { e.javaClass.simpleName }
    }
}
