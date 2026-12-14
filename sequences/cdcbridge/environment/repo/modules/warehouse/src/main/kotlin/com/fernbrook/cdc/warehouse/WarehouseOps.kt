package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.core.HouseClock
import com.fernbrook.cdc.policy.PolicyException
import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import java.nio.file.Files
import java.nio.file.Path
import java.sql.Timestamp
import kotlin.io.path.name

/** One file under `warehouse/ops/`: `NNNN_name.yaml` with a `kind` and the kind's parameters. */
data class WarehouseOpStep(val number: Int, val name: String, val kind: String, val params: YamlView, val path: Path) {
    val fileName: String get() = path.name
}

/** Runs one kind of ops step. Handlers write rows only through the applier (ADR 0002, 0008). */
fun interface OpHandler {
    fun run(step: WarehouseOpStep, log: (String) -> Unit)
}

/** The op kinds deploy knows. A step of an unregistered kind is refused before anything runs. */
class OpRegistry {
    private val handlers = LinkedHashMap<String, Pair<String, OpHandler>>()

    fun register(kind: String, help: String, handler: OpHandler) {
        handlers[kind] = help to handler
    }

    fun handler(kind: String): OpHandler = handlers[kind]?.second
        ?: throw LedgerException("unknown op kind '$kind' (known: ${handlers.keys.sorted()})")

    fun kinds(): Map<String, String> = handlers.mapValues { it.value.first }.toSortedMap()
}

/** The warehouse ops ledger, `meta.ops_applied` (ADR 0008). */
class WarehouseOps(private val warehouse: Warehouse, private val dir: Path, private val registry: OpRegistry) {
    companion object {
        private val FILE = Regex("(\\d{4})_([a-z0-9_]+)\\.ya?ml")

        fun steps(dir: Path): List<WarehouseOpStep> {
            if (!Files.isDirectory(dir)) return emptyList()
            return Files.list(dir).use { it.toList() }.mapNotNull { p ->
                val m = FILE.matchEntire(p.name) ?: return@mapNotNull null
                val view = YamlView(p.toString(), YamlDocs.load(p))
                SourceKind.check(view, p)
                WarehouseOpStep(m.groupValues[1].toInt(), m.groupValues[2], view.string("kind"), view, p)
            }.sortedBy { it.number }
        }
    }

    private object SourceKind {
        fun check(view: YamlView, p: Path) {
            if (!view.has("kind")) throw PolicyException("$p: 'kind' is required")
        }
    }

    fun applied(): Map<Int, String> =
        warehouse.query("SELECT number, name FROM meta.ops_applied ORDER BY number") { it.getInt(1) to it.getString(2) }.toMap()

    fun pending(): List<WarehouseOpStep> {
        val applied = applied()
        val highest = applied.keys.maxOrNull() ?: 0
        return steps(dir).filter { s ->
            val done = applied[s.number]
            when {
                done == s.name -> false
                done != null -> throw LedgerException("warehouse/ops/${s.fileName}: number ${s.number} was applied as '$done'")
                s.number <= highest -> throw LedgerException(
                    "warehouse/ops/${s.fileName}: number ${s.number} is at or below the highest applied ($highest); use ${highest + 1} or above"
                )
                else -> true
            }
        }
    }

    fun applyPending(log: (String) -> Unit): Int {
        val todo = pending()
        todo.forEach { registry.handler(it.kind) }
        for (step in todo) {
            registry.handler(step.kind).run(step, log)
            warehouse.execute(
                "INSERT INTO meta.ops_applied (number, name, kind, applied_at) VALUES (?, ?, ?, ?)",
                step.number, step.name, step.kind, Timestamp.from(HouseClock.now()),
            )
            log("warehouse_ops: applied ${step.fileName} (${step.kind})")
        }
        return todo.size
    }
}
