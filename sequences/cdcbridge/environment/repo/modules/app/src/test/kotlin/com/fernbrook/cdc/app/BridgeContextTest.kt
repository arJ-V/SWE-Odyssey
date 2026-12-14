package com.fernbrook.cdc.app

import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test
import java.nio.file.Path

/**
 * What a command or the bridge is pointed at: the tree's root, the source and slot, the warehouse
 * file. Built from explicit environments, so nothing here reads the test JVM's own.
 */
class BridgeContextTest {
    private val root: Path = TestRepo.root()
    private val env = mapOf("PGHOST" to "db.scratch.test", "PGPORT" to "5433", "PGDATABASE" to "store", "PGUSER" to "builder",
        "PGPASSWORD" to "not-a-secret", "CDC_SLOT" to "bridge_test", "CDC_PUBLICATION" to "pub_test")

    @Test
    fun `the main context follows the environment over deploy's settings`() {
        val ctx = BridgeContext(root, env = env)
        ctx.config.jdbcUrl shouldBe "jdbc:postgresql://db.scratch.test:5433/store"
        ctx.config.user shouldBe "builder"
        ctx.config.slot shouldBe "bridge_test"
        ctx.config.publication shouldBe "pub_test"
        ctx.warehousePath shouldBe root.resolve(".cdc/warehouse.duckdb")
        BridgeContext(root, env = env + ("CDC_WAREHOUSE" to "/tmp/elsewhere.duckdb")).warehousePath shouldBe Path.of("/tmp/elsewhere.duckdb")
    }

    @Test
    fun `a rehearsal reads its clone through its own slot into its own warehouse`() {
        val ctx = BridgeContext(root, rehearsal = "refund_channel", env = env)
        ctx.config.database shouldBe "shop_rh_refund_channel"
        ctx.config.slot shouldBe "rh_refund_channel"
        ctx.config.publication shouldBe "pub_test"
        ctx.config.host shouldBe "db.scratch.test"
        ctx.warehousePath shouldBe root.resolve(".cdc/rehearse/refund_channel/warehouse.duckdb")
    }

    @Test
    fun `the policy is the tree's tables yaml`() {
        val ctx = BridgeContext(root, env = env)
        ctx.policy.tables.keys.contains("invoices") shouldBe true
        ctx.policy.publication shouldBe ctx.policy.file.publication
    }

    @Test
    fun `the root is found from an option, the environment, or upwards`() {
        BridgeContext.findRoot("/srv/somewhere/../tree", emptyMap()) shouldBe Path.of("/srv/tree")
        BridgeContext.findRoot(null, mapOf("CDC_ROOT" to "/srv/other")) shouldBe Path.of("/srv/other")
        BridgeContext.findRoot(null, emptyMap()) shouldBe root
    }
}
