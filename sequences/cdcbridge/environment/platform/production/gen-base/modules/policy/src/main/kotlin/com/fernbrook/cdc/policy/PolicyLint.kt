package com.fernbrook.cdc.policy

import com.charleskorn.kaml.Yaml
import com.charleskorn.kaml.YamlConfiguration
import com.fernbrook.cdc.core.Codecs
import com.fernbrook.cdc.core.PgTypes
import com.fernbrook.cdc.core.TypeModifiers
import java.nio.file.Files
import java.nio.file.Path

/** The findings of one lint run, in a stable order (by place, then code). */
class LintReport(issues: List<PolicyIssue>, val sourceChecked: Boolean) {
    val issues: List<PolicyIssue> = issues.sortedWith(compareBy({ it.where }, { it.code }, { it.message }))

    fun count(severity: Severity): Int = issues.count { it.severity == severity }

    /** No errors and no warnings; notes are information. */
    val clean: Boolean get() = issues.none { it.severity != Severity.NOTE }

    /** 1 with errors, or with warnings under [strict]; else 0. */
    fun exitCode(strict: Boolean = false): Int = when {
        count(Severity.ERROR) > 0 -> 1
        strict && count(Severity.WARNING) > 0 -> 1
        else -> 0
    }

    fun render(notes: Boolean = true): String = buildString {
        for (i in issues) if (notes || i.severity != Severity.NOTE) append(i.render()).append('\n')
        append("${count(Severity.ERROR)} error(s), ${count(Severity.WARNING)} warning(s), ${count(Severity.NOTE)} note(s)")
        if (!sourceChecked) append("; source not checked")
        append('\n')
    }
}

/**
 * `cdcctl policy lint`: checks tables.yaml on its own, against the warehouse catalog, and (given
 * [SourceShapes]) against the source relations its entries name. It reports; it never edits the
 * file, and a column the policy does not decide is reported as such (P404), not given a decision.
 *
 * Unlike [TablesLoader], which stops at the first problem, the lint collects every finding. The
 * loader's own validation still runs last ([LintRules] P107), so a rule added to
 * [Policy.validate] is reported here before anyone writes a lint rule for it.
 */
class PolicyLint(
    private val root: Path,
    private val catalog: WarehouseCatalog? = WarehouseCatalog.load(root),
    private val bridgePublication: String? = bridgeEnv(root)["CDC_PUBLICATION"],
) {
    private val issues = ArrayList<PolicyIssue>()

    private fun add(code: String, where: String, message: String) {
        issues += LintRules.issue(code, where, message)
    }

    /** Lints the repository's tables.yaml; with [source], also against the source. */
    fun run(source: SourceShapes? = null): LintReport {
        issues.clear()
        val path = root.resolve("tables.yaml")
        val file = try {
            yaml.decodeFromString(TablesFile.serializer(), Files.readString(path))
        } catch (e: Exception) {
            add("P100", "tables.yaml", (e.message ?: e.toString()).lineSequence().first())
            return LintReport(issues.toList(), sourceChecked = false)
        }
        lintFile(file)
        catalog?.let { lintCatalog(file, it) }
        if (source != null) lintSource(file, source)
        loaderRules(file)
        return LintReport(issues.toList(), sourceChecked = source != null)
    }

    private fun where(table: String, column: String? = null) = "tables.yaml#$table" + (column?.let { ".$it" } ?: "")

    private fun decided(e: TableEntry): List<Pair<String, String>> =
        e.columns.allow.map { it to "allow" } + e.columns.hash.keys.map { it to "hash" } +
            e.columns.redact.map { it to "redact" } + e.columns.exclude.map { it to "exclude" }

    private fun lintFile(file: TablesFile) {
        if (bridgePublication != null && bridgePublication != file.publication) {
            add("P112", "tables.yaml", "publication '${file.publication}', deploy/bridge.env has '$bridgePublication'")
        }
        val bySource = file.tables.entries.groupBy({ it.value.source }, { it.key })
        for ((source, names) in bySource) {
            if (names.size > 1) add("P110", where(names.sorted().first()), "$source is also the source of ${names.sorted().drop(1).joinToString(", ")}")
        }
        for ((name, e) in file.tables) {
            if (!TABLE_NAME.matches(name)) add("P101", where(name), "'$name'")
            if (e.key.isEmpty()) add("P102", where(name), "no key columns")
            if (!e.source.contains('.')) add("P103", where(name), "source '${e.source}'")
            if (e.owner.isNullOrBlank()) add("P111", where(name), "no owner")
            val decisions = decided(e)
            for ((column, ds) in decisions.groupBy({ it.first }, { it.second })) {
                if (ds.size > 1) add("P104", where(name, column), ds.joinToString(" and "))
            }
            for (k in e.key) {
                if (k !in e.columns.allow) {
                    val d = decisions.firstOrNull { it.first == k }?.second ?: "not decided"
                    add("P105", where(name, k), "key column is $d")
                }
            }
            for ((column, kind) in e.columns.hash) {
                if (kind !in MaskKinds.ALL) add("P106", where(name, column), "mask kind '$kind' (known: ${MaskKinds.ALL.sorted().joinToString(", ")})")
            }
        }
    }

    private fun lintCatalog(file: TablesFile, catalog: WarehouseCatalog) {
        for ((name, e) in file.tables) {
            val t = catalog.raw(name)
            if (t == null) {
                add("P200", where(name), "raw.$name is not in docs/warehouse/catalog.yaml")
                continue
            }
            val kept = e.columns.allow + e.columns.hash.keys + e.columns.redact
            for (c in kept.distinct()) if (c !in t.columns) add("P201", where(name, c), "raw.$name.$c is not in docs/warehouse/catalog.yaml")
            for (c in e.columns.allow) if (c in t.personal) add("P202", where(name, c), "the catalog lists raw.$name.$c as personal")
            if (e.owner != null && t.owner != null && e.owner != t.owner) add("P203", where(name), "owner ${e.owner}, the catalog says ${t.owner}")
        }
    }

    private fun lintSource(file: TablesFile, source: SourceShapes) {
        for ((name, e) in file.tables) {
            if (!e.source.contains('.')) continue
            val rel = source.relation(e.source)
            if (rel == null) {
                add("P400", where(name), "${e.source} does not exist at the source")
                continue
            }
            if (rel.kind != "table" && rel.kind != "partitioned table") {
                add("P408", where(name), "${e.source} is a ${rel.kind}")
                continue
            }
            val sourceColumns = rel.columns.map { it.name }.toSet()
            val decisions = decided(e)
            for ((column, d) in decisions) {
                if (column !in sourceColumns && column !in e.key) add("P401", where(name, column), "$d, but ${e.source} has no column $column")
            }
            for (k in e.key) if (k !in sourceColumns) add("P402", where(name, k), "${e.source} has no column $k")
            if (e.key.all { it in sourceColumns } && !isUniqueKey(rel, e.key)) {
                add("P403", where(name), "key [${e.key.joinToString(", ")}] is not the primary key or a unique index over NOT NULL columns of ${e.source}")
            }
            val named = decisions.map { it.first }.toSet()
            for (c in rel.columns) {
                if (c.name !in named) add("P404", where(name, c.name), "${c.type} column of ${e.source} is not decided; default-deny applies")
            }
            for ((column, _) in e.columns.hash) {
                val c = rel.column(column) ?: continue
                if (!hashTextStable(c.typeOid)) add("P405", where(name, column), "hashes a ${c.type} value")
            }
            for (column in e.columns.allow) {
                val c = rel.column(column) ?: continue
                if (!Codecs.knows(c.typeOid)) {
                    add("P406", where(name, column), "${c.type}: the warehouse column is ${SchemaMap.duckType(c.typeOid, c.typmod)}")
                }
                if (c.typeOid == PgTypes.NUMERIC) {
                    val m = TypeModifiers.numeric(c.typmod)
                    if (m != null && m.precision > MAX_DECIMAL_PRECISION) {
                        add("P407", where(name, column), "${c.type}: the warehouse column is ${SchemaMap.duckType(c.typeOid, c.typmod)}")
                    }
                }
            }
        }
    }

    private fun isUniqueKey(rel: SourceRelationShape, key: List<String>): Boolean = rel.uniqueKeys.any { u ->
        u.columns.toSet() == key.toSet() && (u.primary || u.columns.all { c -> rel.column(c)?.notNull == true })
    }

    /** Runs the loader's validation and reports what it rejects that the lint did not already. */
    private fun loaderRules(file: TablesFile) {
        val message = try {
            Policy(file).validate()
            return
        } catch (e: PolicyException) {
            e.message ?: return
        }
        val place = Regex("tables\\.yaml#([^:.\\s]+)").find(message)?.groupValues?.get(1)
        val alreadyReported = place != null && issues.any {
            it.severity == Severity.ERROR && (it.where == where(place) || it.where.startsWith(where(place) + "."))
        }
        if (!alreadyReported) add("P107", place?.let { where(it) } ?: "tables.yaml", message.substringAfter(": "))
    }

    companion object {
        private val yaml = Yaml(configuration = YamlConfiguration(strictMode = true))
        private val TABLE_NAME = Regex("[a-z][a-z0-9_]*")
        const val MAX_DECIMAL_PRECISION = 38

        /**
         * Types whose decoded value prints as Postgres prints it (so the bridge hashes the same text
         * the source has): text, integers, numerics at their scale, dates, uuids, json kept as text,
         * and types the codec table keeps as text. Not `character(n)`: its codec drops the padding.
         */
        fun hashTextStable(typeOid: Int): Boolean = when (typeOid) {
            PgTypes.TEXT, PgTypes.VARCHAR, PgTypes.INT2, PgTypes.INT4, PgTypes.INT8, PgTypes.OID,
            PgTypes.NUMERIC, PgTypes.DATE, PgTypes.UUID, PgTypes.JSON, PgTypes.JSONB -> true
            else -> !Codecs.knows(typeOid)
        }

        /** deploy/bridge.env as a map (comments and blank lines skipped); empty when the file is missing. */
        fun bridgeEnv(root: Path): Map<String, String> {
            val path = root.resolve("deploy/bridge.env")
            if (!Files.isRegularFile(path)) return emptyMap()
            return Files.readAllLines(path).map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") && '=' in it }
                .associate { it.substringBefore('=').trim() to it.substringAfter('=').trim() }
        }
    }
}
