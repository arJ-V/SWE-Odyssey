package com.fernbrook.cdc.apply

import com.fernbrook.cdc.core.Lsn
import com.fernbrook.cdc.core.PgOutputDecoder
import com.fernbrook.cdc.core.PgTypes
import com.fernbrook.cdc.core.TransactionAssembler
import com.fernbrook.cdc.policy.MaskSettings
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.TablesLoader
import com.fernbrook.cdc.testkit.PgOutputBuilder
import com.fernbrook.cdc.testkit.ScratchWarehouse
import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class ApplierTest {
    private val columns = listOf(
        Triple("id", PgTypes.INT8, -1), Triple("customer_id", PgTypes.INT8, -1), Triple("title", PgTypes.TEXT, -1),
        Triple("status", PgTypes.TEXT, -1), Triple("terms", PgTypes.TEXT, -1),
    )

    private fun tx(builder: PgOutputBuilder.() -> Unit): List<ByteArray> = listOf(PgOutputBuilder().apply(builder).build())

    @Test
    fun `an older change never overwrites a newer one`() {
        ScratchWarehouse.create().use { wh ->
            val policy = TablesLoader.load(TestRepo.root())
            val applier = Applier(wh, policy, Masker(emptyMap(), MaskSettings.DEFAULT), "test")
            val asm = TransactionAssembler()
            fun feed(vararg msgs: PgOutputBuilder) = msgs.mapNotNull { asm.accept(PgOutputDecoder.decode(it.build())) }
            val rel = PgOutputBuilder().relation(7, "app", "contracts", 'd', columns, setOf("id"))
            val newer = feed(
                PgOutputBuilder().begin(200, 0, 2), rel,
                PgOutputBuilder().insert(7, listOf("1", "5", "t", "active", "terms v2")),
                PgOutputBuilder().commit(200, 200, 0),
            )
            val older = feed(
                PgOutputBuilder().begin(100, 0, 1),
                PgOutputBuilder().insert(7, listOf("1", "5", "t", "draft", "terms v1")),
                PgOutputBuilder().commit(100, 100, 0),
            )
            wh.transaction { applier.apply(newer + older) }
            wh.scalar("SELECT status FROM raw.contracts WHERE id = 1") shouldBe "active"
            wh.scalar("SELECT _cdc_lsn FROM raw.contracts WHERE id = 1") shouldBe 200L
            (wh.scalar("SELECT count(*) FROM hist.contracts_changes") as Number).toInt() shouldBe 2
            Lsn(200) shouldBe Lsn(200)
        }
    }
}
