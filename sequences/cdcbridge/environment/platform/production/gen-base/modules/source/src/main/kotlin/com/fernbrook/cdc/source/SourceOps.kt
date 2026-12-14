package com.fernbrook.cdc.source

import com.fernbrook.cdc.policy.PolicyException
import com.fernbrook.cdc.policy.YamlDocs
import com.fernbrook.cdc.policy.YamlView
import java.nio.file.Files
import java.nio.file.Path
import kotlin.io.path.name

/** One file under `source/ops/`: `NNNN_name.yaml`. */
data class SourceOpStep(val number: Int, val name: String, val kind: String, val params: YamlView, val path: Path)

data class AppliedOp(val number: Int, val name: String, val kind: String, val appliedAt: String)

/**
 * The source ops ledger (ADR 0007): changes to the shop's publication and replica identities, as
 * numbered steps applied once through [CdcAdmin] and recorded in `cdc_state.ops_applied` in the
 * source database. Steps applied everywhere are pruned from the tree, so a number at or below the
 * highest applied one is refused unless it is already recorded.
 */
class SourceOps(private val source: Source, private val root: Path) {
    companion object {
        val KINDS = setOf("add_table", "drop_table", "set_publish", "set_partition_root", "set_replica_identity")
        private val FILE = Regex("(\\d{4})_([a-z0-9_]+)\\.ya?ml")

        fun steps(root: Path): List<SourceOpStep> {
            val dir = root.resolve("source/ops")
            if (!Files.isDirectory(dir)) return emptyList()
            return Files.list(dir).use { s -> s.toList() }.mapNotNull { p ->
                val m = FILE.matchEntire(p.name) ?: return@mapNotNull null
                val view = YamlView(p.toString(), YamlDocs.load(p))
                val kind = view.string("kind")
                if (kind !in KINDS) throw PolicyException("$p: kind \"$kind\" is not a source op kind (${KINDS.sorted()})")
                SourceOpStep(m.groupValues[1].toInt(), m.groupValues[2], kind, view, p)
            }.sortedBy { it.number }
        }
    }

    fun applied(): List<AppliedOp> = source.use { c ->
        c.rows("SELECT number::text, name, kind, applied_at::text FROM cdc_state.ops_applied ORDER BY number")
            .map { AppliedOp(it["number"]!!.toInt(), it["name"]!!, it["kind"]!!, it["applied_at"]!!) }
    }

    /** Steps in the tree not yet applied, after the pruning check. */
    fun pending(): List<SourceOpStep> {
        val applied = applied().associateBy { it.number }
        val highest = applied.keys.maxOrNull() ?: 0
        return steps(root).filter { step ->
            val done = applied[step.number]
            when {
                done != null && done.name == step.name -> false
                done != null -> throw SourceOpException(
                    "source/ops/${step.path.name}: number ${step.number} was applied as '${done.name}'; numbers are never reused"
                )
                step.number <= highest -> throw SourceOpException(
                    "source/ops/${step.path.name}: number ${step.number} is at or below the highest applied (${highest}); use ${highest + 1} or above"
                )
                else -> true
            }
        }
    }

    /** Applies every pending step in order; each in its own transaction with its ledger row. */
    fun applyPending(log: (String) -> Unit): Int {
        val todo = pending()
        for (step in todo) {
            source.use { c ->
                c.autoCommit = false
                try {
                    val admin = CdcAdmin(c)
                    when (step.kind) {
                        "add_table" -> step.params.strings("tables").ifEmpty { listOf(step.params.string("table")) }.forEach { admin.addTable(it) }
                        "drop_table" -> step.params.strings("tables").ifEmpty { listOf(step.params.string("table")) }.forEach { admin.dropTable(it) }
                        "set_publish" -> admin.setPublish(step.params.string("publish"))
                        "set_partition_root" -> admin.setPartitionRoot(step.params.string("value").toBooleanStrict())
                        "set_replica_identity" -> admin.setReplicaIdentity(step.params.string("table"), step.params.string("identity"))
                    }
                    c.execute(
                        "INSERT INTO cdc_state.ops_applied (number, name, kind, applied_at) VALUES (?, ?, ?, now())",
                        step.number, step.name, step.kind,
                    )
                    c.commit()
                    log("source_ops: applied ${step.path.name} (${step.kind})")
                } catch (e: Exception) {
                    c.rollback()
                    throw SourceOpException("source/ops/${step.path.name}: ${e.message}")
                }
            }
        }
        return todo.size
    }
}
