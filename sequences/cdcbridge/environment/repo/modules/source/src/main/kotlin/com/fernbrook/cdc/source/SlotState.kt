package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.SlotRetention
import com.fernbrook.cdc.core.WalGeometry
import java.sql.Connection

/**
 * Whose a slot is, as far as this repository can tell from its name and settings: the bridge's
 * own slot (`CDC_SLOT`), a rehearsal's (`rh_<name>`, ADR 0011), or anyone else's. Other slots
 * belong to other consumers of the cluster; cdcctl reports them and leaves them alone.
 */
enum class SlotRole(val label: String) {
    BRIDGE("bridge"),
    REHEARSAL("rehearsal"),
    OTHER("other");

    companion object {
        const val REHEARSAL_PREFIX = "rh_"

        fun of(name: String, bridgeSlot: String): SlotRole = when {
            name == bridgeSlot -> BRIDGE
            name.startsWith(REHEARSAL_PREFIX) -> REHEARSAL
            else -> OTHER
        }
    }
}

/**
 * What `wal_status` means for a slot (Postgres 13+). `reserved` and `extended` are healthy;
 * `unreserved` means the WAL the slot needs is past `max_slot_wal_keep_size` and will be removed
 * at the next checkpoint unless the slot catches up; `lost` means it was removed: the slot can no
 * longer be read, and what it had not yet delivered is gone with it.
 */
enum class WalStatus(val text: String, val readable: Boolean) {
    RESERVED("reserved", true),
    EXTENDED("extended", true),
    UNRESERVED("unreserved", true),
    LOST("lost", false),
    UNKNOWN("-", true);

    companion object {
        fun of(text: String?): WalStatus = entries.firstOrNull { it.text == text } ?: UNKNOWN
    }
}

/**
 * One replication slot as `pg_replication_slots` shows it, with every column the health report
 * needs. [SlotInfo] (the inspector's summary) is the subset `source slots` prints.
 */
data class SlotState(
    val name: String,
    val plugin: String?,
    val slotType: String,
    val database: String?,
    val temporary: Boolean,
    val active: Boolean,
    val activePid: Int?,
    /** `age(xmin)` of a physical slot's feedback xmin, when it has one. */
    val xminAge: Long?,
    /** `age(catalog_xmin)`: how many transactions the slot keeps the catalogs from being vacuumed past. */
    val catalogXminAge: Long?,
    val restartLsn: Lsn?,
    val confirmedFlush: Lsn?,
    val walStatus: WalStatus,
    /** Bytes that can still be written before the slot's WAL is in danger; null when unlimited. */
    val safeWalSize: Long?,
    val twoPhase: Boolean,
    /** Postgres 16: a logical slot on a standby invalidated by a recovery conflict. Null before 16. */
    val conflicting: Boolean?,
) {
    val logical: Boolean get() = slotType == "logical"

    fun role(bridgeSlot: String): SlotRole = SlotRole.of(name, bridgeSlot)

    fun info(): SlotInfo = SlotInfo(name, plugin ?: "", database, active, confirmedFlush, restartLsn, walStatus.text.takeIf { walStatus != WalStatus.UNKNOWN })

    /** Bytes between the slot's confirmed position and [current]; null for a slot never confirmed. */
    fun behind(current: Lsn): Long? = confirmedFlush?.let { if (current >= it) current.value - it.value else 0L }

    /** What the slot holds on disk at [current] (from `restart_lsn`), or null for a slot that reserves nothing. */
    fun retention(current: Lsn, geometry: WalGeometry): SlotRetention? = SlotRetention.of(restartLsn, confirmedFlush, current, geometry)
}

/** Reads `pg_replication_slots`. Columns added after Postgres 14 are read only where the server has them. */
object SlotReader {
    fun query(serverVersionNum: Int): String {
        val conflicting = if (serverVersionNum >= 160000) "conflicting::text" else "NULL::text"
        return "SELECT slot_name, plugin, slot_type, database, temporary::text, active::text, active_pid::text, " +
            "age(xmin)::text AS xmin_age, age(catalog_xmin)::text AS catalog_xmin_age, " +
            "restart_lsn::text, confirmed_flush_lsn::text, wal_status, safe_wal_size::text, two_phase::text, " +
            "$conflicting AS conflicting " +
            "FROM pg_replication_slots ORDER BY slot_name"
    }

    fun read(c: Connection, serverVersionNum: Int): List<SlotState> = c.rows(query(serverVersionNum)).map(::fromRow)

    fun fromRow(r: Map<String, String?>): SlotState = SlotState(
        name = r["slot_name"]!!,
        plugin = r["plugin"],
        slotType = r["slot_type"] ?: "logical",
        database = r["database"],
        temporary = r["temporary"] == "true",
        active = r["active"] == "true",
        activePid = r["active_pid"]?.toIntOrNull(),
        xminAge = r["xmin_age"]?.toLongOrNull(),
        catalogXminAge = r["catalog_xmin_age"]?.toLongOrNull(),
        restartLsn = Lsn.parseOrNull(r["restart_lsn"]),
        confirmedFlush = Lsn.parseOrNull(r["confirmed_flush_lsn"]),
        walStatus = WalStatus.of(r["wal_status"]),
        safeWalSize = r["safe_wal_size"]?.toLongOrNull(),
        twoPhase = r["two_phase"] == "true",
        conflicting = r["conflicting"]?.let { it == "true" },
    )
}
