package com.fernbrook.cdc.warehouse

import com.fernbrook.cdc.policy.YamlDocs
import java.nio.file.Files
import java.nio.file.Path
import kotlin.io.path.name

/** The three ledgers of ADR 0007 and 0008: where their steps live and where they are recorded. */
enum class Ledger(val title: String, val dir: String, val record: String, val hasKinds: Boolean) {
    SOURCE_OPS("source ops", "source/ops", "the source's cdc_state.ops_applied", true),
    MIGRATIONS("warehouse migrations", "warehouse/migrations", "meta.schema_migrations", false),
    WAREHOUSE_OPS("warehouse ops", "warehouse/ops", "meta.ops_applied", true),
}

/** A step file in the tree. [kind] is null for migrations, and for a step whose YAML cannot be read ([problem]). */
data class TreeStep(val number: Int, val name: String, val kind: String?, val file: String, val problem: String? = null)

/** A step a ledger records as applied. */
data class AppliedStep(val number: Int, val name: String, val kind: String?, val appliedAt: String?)

/**
 * Where a step stands. [blocksDeploy] marks the states `cdcctl deploy` refuses: deploy checks a
 * ledger's steps before it runs any of them, so one such step stops every step after it.
 */
enum class StepState(val label: String, val blocksDeploy: Boolean) {
    APPLIED("applied", false),
    PENDING("pending", false),
    BELOW_HIGHEST("below the highest applied", true),
    NUMBER_TAKEN("number applied under another name", true),
    DUPLICATE_NUMBER("number used by two files", true),
    UNKNOWN_KIND("kind this build does not know", true),
    UNREADABLE("file cannot be read", true),
    KIND_DIFFERS("applied as another kind", false),
    PRUNED("applied, pruned from the tree", false),
}

data class StepDiff(val number: Int, val name: String, val state: StepState, val detail: String? = null)

data class LedgerReport(val ledger: Ledger, val steps: List<StepDiff>, val highestApplied: Int?, val highestInTree: Int?) {
    val nextFree: Int get() = maxOf(highestApplied ?: 0, highestInTree ?: 0) + 1
    val blocking: List<StepDiff> get() = steps.filter { it.state.blocksDeploy }
    val pending: List<StepDiff> get() = steps.filter { it.state == StepState.PENDING }
    fun count(state: StepState): Int = steps.count { it.state == state }
}

/**
 * `cdcctl ops diff`: each ledger's tree against its record, every step at once. `cdcctl deploy`
 * stops at the first step it refuses and `ops list` prints applied and pending side by side; this
 * says, for every step, what deploy will do with it and why, and the next free number.
 *
 * The rules are deploy's (`Migrations.pending`, `WarehouseOps.pending`, `SourceOps.pending`): a
 * number recorded under the same name is applied; under another name, refused (numbers are never
 * reused); a new number at or below the highest applied, refused (applied steps are pruned, so a
 * low number cannot be told from one already run); above it, pending. A warehouse ops step whose
 * kind the op registry lacks makes deploy refuse the whole ledger before running anything.
 *
 * Read-only: the tree's files and the ledgers' tables, nothing else.
 */
class LedgerDiff(private val knownKinds: Map<Ledger, Set<String>> = emptyMap()) {

    fun compare(ledger: Ledger, tree: List<TreeStep>, applied: List<AppliedStep>): LedgerReport {
        val byNumber = applied.associateBy { it.number }
        val highest = applied.maxOfOrNull { it.number }
        val treeNumbers = tree.groupBy { it.number }
        val kinds = knownKinds[ledger]
        val out = ArrayList<StepDiff>()
        for (step in tree.sortedWith(compareBy({ it.number }, { it.name }))) {
            val done = byNumber[step.number]
            val twin = treeNumbers[step.number]!!.size > 1
            out += when {
                step.problem != null -> StepDiff(step.number, step.name, StepState.UNREADABLE, step.problem)
                done != null && done.name == step.name -> {
                    if (ledger.hasKinds && done.kind != null && step.kind != null && done.kind != step.kind) {
                        StepDiff(step.number, step.name, StepState.KIND_DIFFERS, "recorded as ${done.kind}, the file says ${step.kind}; editing an applied step changes nothing")
                    } else StepDiff(step.number, step.name, StepState.APPLIED, done.appliedAt)
                }
                done != null -> StepDiff(step.number, step.name, StepState.NUMBER_TAKEN, "applied as '${done.name}'")
                twin -> StepDiff(step.number, step.name, StepState.DUPLICATE_NUMBER, treeNumbers[step.number]!!.joinToString(", ") { it.file })
                highest != null && step.number <= highest -> StepDiff(step.number, step.name, StepState.BELOW_HIGHEST, "highest applied is %04d; use %04d or above".format(highest, highest + 1))
                ledger.hasKinds && kinds != null && step.kind != null && step.kind !in kinds ->
                    StepDiff(step.number, step.name, StepState.UNKNOWN_KIND, "'${step.kind}' (known: ${kinds.sorted().joinToString(", ")})")
                else -> StepDiff(step.number, step.name, StepState.PENDING, step.kind)
            }
        }
        val inTree = tree.map { it.number }.toSet()
        for (a in applied.sortedBy { it.number }) {
            if (a.number !in inTree) out += StepDiff(a.number, a.name, StepState.PRUNED, a.appliedAt)
        }
        return LedgerReport(ledger, out.sortedWith(compareBy({ it.number }, { it.name })), highest, tree.maxOfOrNull { it.number })
    }

    /**
     * Two warehouses' records of one ledger side by side (this tree's warehouse against
     * production's, or a rehearsal's copy): the steps one has applied and the other has not, and
     * numbers the two recorded under different names. A release applies the first list to
     * production; the second must be empty.
     */
    fun between(left: List<AppliedStep>, right: List<AppliedStep>): Divergence {
        val l = left.associateBy { it.number }
        val r = right.associateBy { it.number }
        return Divergence(
            onlyLeft = left.filter { it.number !in r }.sortedBy { it.number },
            onlyRight = right.filter { it.number !in l }.sortedBy { it.number },
            conflicting = left.mapNotNull { a -> r[a.number]?.takeIf { it.name != a.name }?.let { a to it } }.sortedBy { it.first.number },
        )
    }

    data class Divergence(
        val onlyLeft: List<AppliedStep>,
        val onlyRight: List<AppliedStep>,
        val conflicting: List<Pair<AppliedStep, AppliedStep>>,
    ) {
        val same: Boolean get() = onlyLeft.isEmpty() && onlyRight.isEmpty() && conflicting.isEmpty()
    }
}

/** Reads a ledger's steps from the tree and its record from a warehouse. */
object LedgerInputs {
    private val STEP_FILE = Regex("(\\d{4})_([a-z0-9_]+)\\.(sql|ya?ml)")

    /**
     * The step files of [ledger] under [root]. Unlike deploy, an unreadable step does not stop
     * the listing: it is reported as [StepState.UNREADABLE] with the reason.
     */
    fun tree(root: Path, ledger: Ledger): List<TreeStep> {
        val dir = root.resolve(ledger.dir)
        if (!Files.isDirectory(dir)) return emptyList()
        val wantSql = ledger == Ledger.MIGRATIONS
        return Files.list(dir).use { it.toList() }.mapNotNull { p ->
            val m = STEP_FILE.matchEntire(p.name) ?: return@mapNotNull null
            if ((m.groupValues[3] == "sql") != wantSql) return@mapNotNull null
            val file = "${ledger.dir}/${p.name}"
            if (wantSql) return@mapNotNull TreeStep(m.groupValues[1].toInt(), m.groupValues[2], null, file)
            try {
                val kind = YamlDocs.load(p)["kind"] as? String
                TreeStep(m.groupValues[1].toInt(), m.groupValues[2], kind, file, if (kind == null) "no 'kind'" else null)
            } catch (e: Exception) {
                TreeStep(m.groupValues[1].toInt(), m.groupValues[2], null, file, e.message?.lineSequence()?.first() ?: e.toString())
            }
        }.sortedBy { it.number }
    }

    fun migrationsApplied(reader: WarehouseReader): List<AppliedStep> =
        reader.read("SELECT number, name, applied_at::VARCHAR FROM meta.schema_migrations ORDER BY number").rows
            .map { AppliedStep(it[0]!!.toInt(), it[1]!!, null, it[2]) }

    fun warehouseOpsApplied(reader: WarehouseReader): List<AppliedStep> =
        reader.read("SELECT number, name, kind, applied_at::VARCHAR FROM meta.ops_applied ORDER BY number").rows
            .map { AppliedStep(it[0]!!.toInt(), it[1]!!, it[2], it[3]) }
}

object LedgerDiffText {
    /** One ledger: blocking and pending steps always, applied ones with [all], pruned ones counted. */
    fun render(r: LedgerReport, all: Boolean = false): String {
        val sb = StringBuilder()
        sb.append("${r.ledger.title} (${r.ledger.dir} against ${r.ledger.record})\n")
        val highest = r.highestApplied?.let { "%04d".format(it) } ?: "none"
        sb.append("  highest applied $highest; next free number %04d\n".format(r.nextFree))
        val shown = r.steps.filter { s ->
            when (s.state) {
                StepState.PRUNED -> false
                StepState.APPLIED -> all
                else -> true
            }
        }
        for (s in shown) {
            val mark = if (s.state.blocksDeploy) "!" else " "
            sb.append("$mark %04d %-36s %s".format(s.number, s.name, s.state.label))
            s.detail?.let { sb.append(": ").append(it) }
            sb.append('\n')
        }
        val applied = r.count(StepState.APPLIED) + r.count(StepState.KIND_DIFFERS)
        val pruned = r.count(StepState.PRUNED)
        sb.append("  $applied applied in the tree, $pruned applied and pruned, ${r.pending.size} pending")
        if (r.blocking.isNotEmpty()) sb.append(", ${r.blocking.size} deploy would refuse")
        sb.append('\n')
        return sb.toString()
    }

    fun renderBetween(ledger: Ledger, d: LedgerDiff.Divergence, leftName: String, rightName: String): String {
        val sb = StringBuilder("${ledger.title}: $leftName against $rightName\n")
        if (d.same) return sb.append("  the same steps\n").toString()
        for (a in d.onlyLeft) sb.append("  %04d %-36s only in %s\n".format(a.number, a.name, leftName))
        for (a in d.onlyRight) sb.append("  %04d %-36s only in %s\n".format(a.number, a.name, rightName))
        for ((a, b) in d.conflicting) sb.append("! %04d %s in %s, %s in %s\n".format(a.number, a.name, leftName, b.name, rightName))
        return sb.toString()
    }
}
