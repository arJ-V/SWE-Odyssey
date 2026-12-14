package com.fernbrook.cdc.source

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.WalGeometry
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class SlotStateTest {
    @Test
    fun `roles come from the bridge's slot name and the rehearsal prefix`() {
        SlotRole.of("bridge_test", "bridge_test") shouldBe SlotRole.BRIDGE
        SlotRole.of("rh_spring_release", "bridge_test") shouldBe SlotRole.REHEARSAL
        SlotRole.of("search_indexer", "bridge_test") shouldBe SlotRole.OTHER
        // A rehearsal's own context uses its rehearsal slot as the bridge's slot.
        SlotRole.of("rh_spring_release", "rh_spring_release") shouldBe SlotRole.BRIDGE
    }

    @Test
    fun `wal_status reads every documented value and tolerates none`() {
        WalStatus.of("reserved") shouldBe WalStatus.RESERVED
        WalStatus.of("extended") shouldBe WalStatus.EXTENDED
        WalStatus.of("unreserved") shouldBe WalStatus.UNRESERVED
        WalStatus.of("lost") shouldBe WalStatus.LOST
        WalStatus.of(null) shouldBe WalStatus.UNKNOWN
        WalStatus.LOST.readable shouldBe false
        WalStatus.UNRESERVED.readable shouldBe true
    }

    @Test
    fun `a catalog row maps to every field`() {
        val s = SlotReader.fromRow(
            mapOf(
                "slot_name" to "search_indexer", "plugin" to "wal2json", "slot_type" to "logical", "database" to "store",
                "temporary" to "false", "active" to "true", "active_pid" to "4711", "xmin_age" to null,
                "catalog_xmin_age" to "250", "restart_lsn" to "2/AB000000", "confirmed_flush_lsn" to "2/AC000028",
                "wal_status" to "extended", "safe_wal_size" to "1048576", "two_phase" to "false", "conflicting" to "false",
            )
        )
        s.name shouldBe "search_indexer"
        s.plugin shouldBe "wal2json"
        s.logical shouldBe true
        s.active shouldBe true
        s.activePid shouldBe 4711
        s.catalogXminAge shouldBe 250L
        s.restartLsn shouldBe Lsn.parse("2/AB000000")
        s.confirmedFlush shouldBe Lsn.parse("2/AC000028")
        s.walStatus shouldBe WalStatus.EXTENDED
        s.safeWalSize shouldBe 1_048_576L
        s.conflicting shouldBe false
    }

    @Test
    fun `a physical slot has no plugin and no confirmed position`() {
        val s = SlotReader.fromRow(
            mapOf("slot_name" to "standby_1", "plugin" to null, "slot_type" to "physical", "database" to null,
                "temporary" to "false", "active" to "false", "restart_lsn" to null, "confirmed_flush_lsn" to null,
                "wal_status" to null, "conflicting" to null)
        )
        s.logical shouldBe false
        s.confirmedFlush shouldBe null
        s.behind(Lsn.parse("1/0")) shouldBe null
        s.retention(Lsn.parse("1/0"), WalGeometry()) shouldBe null
        s.conflicting shouldBe null
        s.info().walStatus shouldBe null
    }

    @Test
    fun `before 16 the query does not ask for conflicting`() {
        SlotReader.query(150004) shouldContain "NULL::text AS conflicting"
        SlotReader.query(160000) shouldContain "conflicting::text AS conflicting"
    }

    @Test
    fun `behind and retention are measured from the current position`() {
        val s = HealthFixtures.slot("bridge_test", confirmed = "3/1A000000", restart = "3/18000000")
        val current = Lsn.parse("3/1B000000")
        s.behind(current) shouldBe (16L shl 20)
        val r = s.retention(current, WalGeometry(16L shl 20))!!
        r.retained.bytes shouldBe (48L shl 20)
        r.segments shouldBe 3L
        r.describe() shouldContain "retains 48 MB (3 segment file(s)) from 3/18000000"
    }

    @Test
    fun `a slot confirmed past the read position is not negative behind`() {
        val s = HealthFixtures.slot("bridge_test", confirmed = "3/1C000000")
        s.behind(Lsn.parse("3/1B000000")) shouldBe 0L
    }

    @Test
    fun `info keeps what source slots prints`() {
        val i = HealthFixtures.slot("bridge_test", wal = WalStatus.RESERVED).info()
        i.name shouldBe "bridge_test"
        i.plugin shouldBe "pgoutput"
        i.walStatus shouldBe "reserved"
        i.confirmedFlush shouldBe Lsn.parse("3/1A000000")
    }
}
