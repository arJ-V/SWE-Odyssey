package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.WalGeometry
import com.fernbrook.cdc.core.WalSizes
import java.sql.Connection

/**
 * One row of `pg_settings`: the raw `setting` text and its `unit`. Postgres reports sizes in the
 * unit of the setting's definition (`wal_keep_size` in MB, `logical_decoding_work_mem` in kB,
 * `wal_segment_size` in B, `shared_buffers` in 8kB pages), and times likewise (`ms`, `s`, `min`),
 * so the unit has to be applied before two settings can be compared.
 */
data class SettingValue(val name: String, val setting: String, val unit: String?) {
    /** The value in bytes, for a size setting; `-1` stays `-1` (Postgres' "no limit"). */
    fun bytes(): Long {
        val n = setting.trim().toLong()
        if (n < 0) return n
        return Math.multiplyExact(n, sizeFactor(unit))
    }

    /** The value in milliseconds, for a time setting; `-1` and `0` stay as they are. */
    fun millis(): Long {
        val n = setting.trim().toLong()
        if (n <= 0) return n
        return Math.multiplyExact(n, timeFactor(unit))
    }

    fun int(): Int = setting.trim().toInt()

    fun bool(): Boolean = setting.trim().lowercase() in setOf("on", "true", "yes", "1")

    companion object {
        /**
         * The factor of a size unit as `pg_settings.unit` prints it. A unit may carry a count
         * (`8kB`, `16MB`): the setting is then a number of such blocks.
         */
        fun sizeFactor(unit: String?): Long {
            if (unit.isNullOrBlank()) return 1
            val m = Regex("(\\d*)\\s*(B|kB|MB|GB|TB)").matchEntire(unit.trim())
                ?: throw IllegalArgumentException("not a size unit: '$unit'")
            val count = m.groupValues[1].ifEmpty { "1" }.toLong()
            return Math.multiplyExact(count, WalSizes.parse("1" + m.groupValues[2]))
        }

        fun timeFactor(unit: String?): Long = when (unit?.trim()) {
            null, "", "ms" -> 1L
            "s" -> 1_000L
            "min" -> 60_000L
            "h" -> 3_600_000L
            "d" -> 86_400_000L
            else -> throw IllegalArgumentException("not a time unit: '$unit'")
        }
    }
}

/**
 * The server settings logical replication depends on, as any role can read them. Postgres 16 is
 * what the bridge is built and tested against; [majorVersion] lets a report say when the source
 * is something else.
 */
data class ReplicationSettings(
    val serverVersionNum: Int,
    val walLevel: String,
    val maxReplicationSlots: Int,
    val maxWalSenders: Int,
    /** `max_slot_wal_keep_size` in bytes; null when unlimited (-1), the default. */
    val maxSlotWalKeepSize: Long?,
    val walKeepSize: Long,
    val walSegmentSize: Long,
    val walBlockSize: Int,
    val walSenderTimeoutMs: Long,
    val logicalDecodingWorkMem: Long,
    val inRecovery: Boolean,
) {
    val majorVersion: Int get() = serverVersionNum / 10_000

    /** `16.6` from `160006`; for 9.6 and older the scheme was different, and the bridge refuses those anyway. */
    val versionText: String get() = "$majorVersion.${serverVersionNum % 100}"

    val geometry: WalGeometry get() = WalGeometry(walSegmentSize, walBlockSize)

    val logical: Boolean get() = walLevel == "logical"

    fun describe(): String = buildString {
        append("PostgreSQL $versionText, wal_level $walLevel, wal_segment_size ${WalSizes.pretty(walSegmentSize)}")
        append(", max_slot_wal_keep_size ${maxSlotWalKeepSize?.let { WalSizes.pretty(it) } ?: "unlimited"}")
        if (walKeepSize > 0) append(", wal_keep_size ${WalSizes.pretty(walKeepSize)}")
        append(", logical_decoding_work_mem ${WalSizes.pretty(logicalDecodingWorkMem)}")
        if (inRecovery) append(", in recovery (a standby)")
    }

    companion object {
        /** The settings read, by name. Each is in `pg_settings` on every supported version. */
        val NAMES = listOf(
            "server_version_num", "wal_level", "max_replication_slots", "max_wal_senders",
            "max_slot_wal_keep_size", "wal_keep_size", "wal_segment_size", "wal_block_size",
            "wal_sender_timeout", "logical_decoding_work_mem",
        )

        fun from(values: Map<String, SettingValue>, inRecovery: Boolean): ReplicationSettings {
            fun v(name: String): SettingValue = values[name]
                ?: throw IllegalStateException("pg_settings has no $name: not a server the bridge supports")
            val keep = v("max_slot_wal_keep_size").bytes()
            return ReplicationSettings(
                serverVersionNum = v("server_version_num").int(),
                walLevel = v("wal_level").setting.trim(),
                maxReplicationSlots = v("max_replication_slots").int(),
                maxWalSenders = v("max_wal_senders").int(),
                maxSlotWalKeepSize = if (keep < 0) null else keep,
                walKeepSize = v("wal_keep_size").bytes(),
                walSegmentSize = v("wal_segment_size").bytes(),
                walBlockSize = v("wal_block_size").int(),
                walSenderTimeoutMs = v("wal_sender_timeout").millis(),
                logicalDecodingWorkMem = v("logical_decoding_work_mem").bytes(),
                inRecovery = inRecovery,
            )
        }

        fun read(c: Connection): ReplicationSettings {
            val values = c.rows(
                "SELECT name, setting, unit FROM pg_settings WHERE name = ANY (?::text[]) ORDER BY name",
                NAMES.joinToString(",", "{", "}"),
            ).associate { it["name"]!! to SettingValue(it["name"]!!, it["setting"] ?: "", it["unit"]) }
            val recovery = c.rows("SELECT pg_is_in_recovery()::text AS r").first()["r"] == "true"
            return from(values, recovery)
        }
    }
}
