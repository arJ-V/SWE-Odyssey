package com.fernbrook.cdc.policy

/** How much a finding matters: errors fail `cdcctl policy lint`, warnings fail it with `--strict`, notes never do. */
enum class Severity(val label: String) { ERROR("error"), WARNING("warning"), NOTE("note") }

/** One finding about the policy: its rule, where (`tables.yaml#invoices.notes`), and what. */
data class PolicyIssue(val code: String, val severity: Severity, val where: String, val message: String) {
    fun render(): String = "${severity.label.padEnd(7)} $code  $where: $message"
}

/**
 * The rules of `cdcctl policy lint`, with what each checks and why: the validation messages, kept
 * in one place so the lint output can stay one line per finding and `cdcctl policy explain <code>`
 * can say the rest. Codes are stable; a retired rule keeps its code unused.
 *
 * - `P1xx`: tables.yaml on its own (ADR 0004)
 * - `P2xx`: tables.yaml against the warehouse catalog (ADR 0001)
 * - `P4xx`: tables.yaml against the source relations it names
 */
object LintRules {
    data class Rule(val code: String, val severity: Severity, val title: String, val why: String, val adr: String)

    val all: List<Rule> = listOf(
        Rule("P100", Severity.ERROR, "tables.yaml does not load",
            "The bridge, every cdcctl command and the gate read tables.yaml; a file that does not parse, or has a key the model does not know, stops all of them.",
            "0004"),
        Rule("P101", Severity.ERROR, "not a table name",
            "Entry names become warehouse table names (raw.<name>, hist.<name>_changes): lowercase letters, digits and underscores, starting with a letter.",
            "0004"),
        Rule("P102", Severity.ERROR, "no key",
            "The applier merges by the key (ADR 0002); an entry without one cannot be applied.",
            "0002"),
        Rule("P103", Severity.ERROR, "source not schema-qualified",
            "Sources are matched against Relation messages, which always carry the schema (app.invoices).",
            "0004"),
        Rule("P104", Severity.ERROR, "column decided twice",
            "Each source column gets exactly one decision; two would make the result depend on the order of the checks.",
            "0004"),
        Rule("P105", Severity.ERROR, "key column not allowed",
            "Key columns are merged on in the clear; a masked key cannot identify a row.",
            "0002"),
        Rule("P106", Severity.ERROR, "unknown mask kind",
            "hash decisions name a mask kind (email, phone, name, text); its normalizer comes from the warehouse's mask settings.",
            "0005"),
        Rule("P107", Severity.ERROR, "rejected by the policy loader",
            "A rule of Policy.validate that the lint has no code of its own for. The loader's message says which.",
            "0004"),
        Rule("P110", Severity.ERROR, "two entries for one source",
            "Changes are routed to an entry by their relation; two entries for one relation would split its rows.",
            "0004"),
        Rule("P111", Severity.WARNING, "no owner",
            "Every replicated table has an owning team who answers questions about its data; the catalog repeats it.",
            "0001"),
        Rule("P112", Severity.WARNING, "publication differs from the bridge's settings",
            "tables.yaml names the publication its entries come through; deploy/bridge.env names the one the bridge reads. They are meant to be the same.",
            "0004"),
        Rule("P200", Severity.WARNING, "warehouse table not in the catalog",
            "Every warehouse table is in docs/warehouse/catalog.yaml with its owner and columns (gate G5 checks the warehouse side).",
            "0001"),
        Rule("P201", Severity.WARNING, "kept column not in the catalog",
            "Columns the warehouse keeps (allow, hash, redact) are documented in the catalog with their meaning.",
            "0001"),
        Rule("P202", Severity.ERROR, "personal column allowed in the clear",
            "Columns the catalog lists as personal are never allowed; hash them (to join on) or redact them (gate G3).",
            "0004"),
        Rule("P203", Severity.WARNING, "owner differs from the catalog",
            "tables.yaml and the catalog name the same owning team for a table.",
            "0001"),
        Rule("P400", Severity.ERROR, "source relation not found",
            "The entry names a relation the source does not have (renamed, dropped, or a typo).",
            "0004"),
        Rule("P401", Severity.WARNING, "decided column not at the source",
            "The entry decides a column the source relation does not have; the decision has no effect and hides that the column went away.",
            "0004"),
        Rule("P402", Severity.ERROR, "key column not at the source",
            "A key column must exist at the source for the applier to merge by it.",
            "0002"),
        Rule("P403", Severity.WARNING, "key is not a unique key of the source",
            "The merge key is the source's primary key or a unique index over NOT NULL columns (ADR 0014); any other key can merge two source rows into one.",
            "0014"),
        Rule("P404", Severity.NOTE, "source column not decided",
            "A column the entry does not decide falls under default-deny. Listed so that a new source column gets a decision on purpose; the lint does not decide it.",
            "0004"),
        Rule("P405", Severity.WARNING, "hash of a value whose bridge text differs from its source text",
            "The bridge hashes the text of the decoded value. For some types the codec table decodes (booleans, floats, timestamps, bytea, its arrays) that text is not what Postgres prints, so a hash computed from the source's text, in a rehearsal or another tool, will not match the warehouse's.",
            "0005"),
        Rule("P406", Severity.NOTE, "allowed column kept as text",
            "The codec table has no codec for the column's type, so the warehouse keeps its text (VARCHAR). Consumers parse it themselves.",
            "0002"),
        Rule("P407", Severity.WARNING, "numeric wider than the warehouse's decimals",
            "DuckDB decimals hold at most 38 digits; the schema map caps a wider numeric's precision at 38, which overflows for values that use the extra digits.",
            "0002"),
        Rule("P408", Severity.ERROR, "source is not a table",
            "Only tables (and partitioned tables) can be published; a view or sequence never sends changes.",
            "0004"),
    )

    private val byCode = all.associateBy { it.code }

    fun rule(code: String): Rule = byCode[code] ?: throw PolicyException("no lint rule $code (known: ${byCode.keys.sorted().joinToString(", ")})")

    fun issue(code: String, where: String, message: String): PolicyIssue = rule(code).let { PolicyIssue(it.code, it.severity, where, message) }

    /** `cdcctl policy explain <code>`. */
    fun explain(code: String): String = rule(code.uppercase()).let { r ->
        "${r.code} (${r.severity.label}): ${r.title}\n${r.why}\nSee docs/adr/${r.adr}-*.md."
    }
}
