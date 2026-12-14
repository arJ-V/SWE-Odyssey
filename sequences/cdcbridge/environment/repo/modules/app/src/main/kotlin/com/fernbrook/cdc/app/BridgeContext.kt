package com.fernbrook.cdc.app

import com.fernbrook.cdc.apply.StreamRunner
import com.fernbrook.cdc.policy.Masker
import com.fernbrook.cdc.policy.Policy
import com.fernbrook.cdc.policy.TablesLoader
import com.fernbrook.cdc.source.Source
import com.fernbrook.cdc.source.SourceConfig
import com.fernbrook.cdc.warehouse.Locations
import com.fernbrook.cdc.warehouse.Meta
import com.fernbrook.cdc.warehouse.Warehouse
import java.nio.file.Path

/**
 * Everything a command or the bridge needs, from the repository root and the environment. With
 * [rehearsal], the source is the rehearsal clone `shop_rh_<name>` and its slot `rh_<name>`, and
 * the warehouse is the rehearsal's copy (runbook `rehearsal.md`).
 */
class BridgeContext(val root: Path, val rehearsal: String? = null, val env: Map<String, String> = Identity.environment()) {
    val locations = Locations(root, env)
    private val baseConfig: SourceConfig by lazy { SourceConfig.load(root, env) }

    val config: SourceConfig by lazy {
        if (rehearsal == null) baseConfig else baseConfig.forDatabase("shop_rh_$rehearsal", "rh_$rehearsal")
    }
    val source: Source by lazy { Source(config) }
    val policy: Policy by lazy { TablesLoader.load(root) }

    val warehousePath: Path
        get() = if (rehearsal == null) locations.warehouse else locations.rehearsalWarehouse(rehearsal)

    fun openWarehouse(readOnly: Boolean = false): Warehouse = Warehouse.open(warehousePath, readOnly)

    fun masker(warehouse: Warehouse): Masker = Masker(Masker.keysFromEnvironment(env), Meta(warehouse).maskSettings())

    fun runner(warehouse: Warehouse, report: (String) -> Unit = {}): StreamRunner = StreamRunner(
        source, warehouse, policy, masker(warehouse), config.slot, config.publication,
        config.batchTxns, config.batchChanges, report = report,
    )

    companion object {
        /** The repository root: `--root`, `CDC_ROOT`, or the nearest directory upwards holding tables.yaml. */
        fun findRoot(explicit: String?, env: Map<String, String> = System.getenv()): Path {
            explicit?.let { return Path.of(it).toAbsolutePath().normalize() }
            env["CDC_ROOT"]?.let { return Path.of(it).toAbsolutePath().normalize() }
            var dir: Path? = Path.of("").toAbsolutePath()
            while (dir != null) {
                if (dir.resolve("tables.yaml").toFile().isFile && dir.resolve("modules").toFile().isDirectory) return dir
                dir = dir.parent
            }
            throw IllegalStateException("not inside a cdcbridge repository (no tables.yaml found upwards); use --root")
        }
    }
}

/**
 * The process environment over the identity file named by `CDC_IDENTITY_FILE` (in a dev shell,
 * `/shared/agent/credentials.env`: PGPASSWORD, the mask keys, the sandbox password). Variables
 * set in the environment win; an unreadable file is ignored.
 */
object Identity {
    fun environment(): Map<String, String> {
        val out = HashMap<String, String>()
        val file = System.getenv("CDC_IDENTITY_FILE")?.let { java.io.File(it) }
        if (file != null && file.canRead()) {
            for (line in file.readLines()) {
                val t = line.trim()
                if (t.isEmpty() || t.startsWith("#") || !t.contains('=')) continue
                out[t.substringBefore('=').trim()] = t.substringAfter('=')
            }
        }
        out.putAll(System.getenv())
        return out
    }
}
