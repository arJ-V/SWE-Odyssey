package com.fernbrook.cdc.source

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class ReplicationSettingsTest {
    private fun values(vararg overrides: Pair<String, Pair<String, String?>>): Map<String, SettingValue> {
        val base = mapOf(
            "server_version_num" to ("160004" to null),
            "wal_level" to ("logical" to null),
            "max_replication_slots" to ("10" to null),
            "max_wal_senders" to ("12" to null),
            "max_slot_wal_keep_size" to ("-1" to "MB"),
            "wal_keep_size" to ("512" to "MB"),
            "wal_segment_size" to ("16777216" to "B"),
            "wal_block_size" to ("8192" to null),
            "wal_sender_timeout" to ("60000" to "ms"),
            "logical_decoding_work_mem" to ("65536" to "kB"),
        ) + overrides
        return base.mapValues { (name, v) -> SettingValue(name, v.first, v.second) }
    }

    @Test
    fun `size units apply their factor, including counted units`() {
        SettingValue("x", "512", "MB").bytes() shouldBe (512L shl 20)
        SettingValue("x", "65536", "kB").bytes() shouldBe (64L shl 20)
        SettingValue("x", "16384", "8kB").bytes() shouldBe (128L shl 20)
        SettingValue("x", "16777216", "B").bytes() shouldBe (16L shl 20)
        SettingValue("x", "8192", null).bytes() shouldBe 8192L
        SettingValue("x", "-1", "MB").bytes() shouldBe -1L
    }

    @Test
    fun `time units apply their factor and keep the special values`() {
        SettingValue("x", "60000", "ms").millis() shouldBe 60_000L
        SettingValue("x", "30", "s").millis() shouldBe 30_000L
        SettingValue("x", "5", "min").millis() shouldBe 300_000L
        SettingValue("x", "0", "ms").millis() shouldBe 0L
        SettingValue("x", "-1", "s").millis() shouldBe -1L
    }

    @Test
    fun `an unknown unit is refused rather than guessed`() {
        shouldThrow<IllegalArgumentException> { SettingValue.sizeFactor("pages") }
        shouldThrow<IllegalArgumentException> { SettingValue.timeFactor("fortnight") }
    }

    @Test
    fun `booleans read as postgres prints them`() {
        SettingValue("x", "on", null).bool() shouldBe true
        SettingValue("x", "off", null).bool() shouldBe false
        SettingValue("x", "true", null).bool() shouldBe true
    }

    @Test
    fun `settings come out typed, -1 keep size as unlimited`() {
        val s = ReplicationSettings.from(values(), inRecovery = false)
        s.majorVersion shouldBe 16
        s.versionText shouldBe "16.4"
        s.logical shouldBe true
        s.maxReplicationSlots shouldBe 10
        s.maxWalSenders shouldBe 12
        s.maxSlotWalKeepSize shouldBe null
        s.walKeepSize shouldBe (512L shl 20)
        s.walSegmentSize shouldBe (16L shl 20)
        s.walSenderTimeoutMs shouldBe 60_000L
        s.logicalDecodingWorkMem shouldBe (64L shl 20)
        s.geometry.segmentSize shouldBe (16L shl 20)
    }

    @Test
    fun `a limited keep size is in bytes`() {
        val s = ReplicationSettings.from(values("max_slot_wal_keep_size" to ("2048" to "MB")), inRecovery = false)
        s.maxSlotWalKeepSize shouldBe (2L shl 30)
    }

    @Test
    fun `the one-line description names what matters for slots`() {
        val s = ReplicationSettings.from(values("wal_segment_size" to ("67108864" to "B")), inRecovery = true)
        val text = s.describe()
        text shouldContain "PostgreSQL 16.4"
        text shouldContain "wal_level logical"
        text shouldContain "wal_segment_size 64 MB"
        text shouldContain "max_slot_wal_keep_size unlimited"
        text shouldContain "wal_keep_size 512 MB"
        text shouldContain "in recovery"
    }

    @Test
    fun `a missing setting says the server is not supported`() {
        val e = shouldThrow<IllegalStateException> { ReplicationSettings.from(values() - "wal_level", inRecovery = false) }
        e.message!! shouldContain "wal_level"
    }

    @Test
    fun `older versions print their major and minor`() {
        ReplicationSettings.from(values("server_version_num" to ("150012" to null)), false).versionText shouldBe "15.12"
    }
}
