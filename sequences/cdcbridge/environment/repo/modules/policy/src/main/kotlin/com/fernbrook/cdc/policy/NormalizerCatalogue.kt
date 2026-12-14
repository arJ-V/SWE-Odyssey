package com.fernbrook.cdc.policy

/**
 * What each normalizer does, with worked examples: the documentation of [Normalizers], kept next
 * to it and checked against it ([verify]), so the description cannot drift from the code.
 *
 * Normalizers are named with a version and never change once named (ADR 0005, runbook
 * `mask-keys.md`): a hash computed today must equal one computed a year ago from the same value,
 * or joins on hashes break. A changed rule is a new name. Which normalizer each mask kind uses is
 * not decided here: that is the warehouse's `meta.mask_settings` (code defaults:
 * [Normalizers.DEFAULTS]).
 */
object NormalizerCatalogue {
    data class Example(val input: String, val output: String)

    data class Entry(
        val name: String,
        /** The mask kind it was written for (email, phone, name, text). */
        val kind: String,
        val summary: String,
        /** The steps, in the order they are applied. */
        val rules: List<String>,
        val examples: List<Example>,
        /** The release that introduced it (CHANGELOG.md). */
        val since: String,
        /** Values that hash the same under it, and why that matters for joins. */
        val equates: String,
    )

    val entries: List<Entry> = listOf(
        Entry(
            name = "email-v1", kind = MaskKinds.EMAIL,
            summary = "Lowercases the whole address.",
            rules = listOf("lowercase every character (Unicode default casing, locale-independent)"),
            examples = listOf(
                Example("Jane.Doe@Example.COM", "jane.doe@example.com"),
                Example("jane.doe+shop@example.com", "jane.doe+shop@example.com"),
                Example(" jane@example.com", " jane@example.com"),
            ),
            since = "3.0.0",
            equates = "addresses that differ only in letter case; surrounding spaces and +tags are kept, so they hash apart",
        ),
        Entry(
            name = "email-v2", kind = MaskKinds.EMAIL,
            summary = "Trims, lowercases, and drops a +tag from the local part.",
            rules = listOf(
                "trim surrounding whitespace",
                "lowercase every character",
                "in the local part (before the last '@'), drop everything from the first '+'",
                "an address without an '@' (or starting with one) is only trimmed and lowercased",
            ),
            examples = listOf(
                Example("  Jane.Doe+shop@Example.COM ", "jane.doe@example.com"),
                Example("jane.doe@example.com", "jane.doe@example.com"),
                Example("j.doe+a+b@example.com", "j.doe@example.com"),
                Example("not-an-address", "not-an-address"),
            ),
            since = "3.9.0",
            equates = "the same mailbox written with different case, padding or +tags; dots in the local part still count",
        ),
        Entry(
            name = "e164-v1", kind = MaskKinds.PHONE,
            summary = "Reduces a phone number to E.164: '+' and digits, UK national numbers made international.",
            rules = listOf(
                "trim, then keep only the digits",
                "a number written with a leading '+' keeps its digits after the '+'",
                "a number starting '00' (international prefix) becomes '+' and the digits after it",
                "a number starting '0' is a UK national number: '+44' and the digits after the '0'",
                "anything else gets a '+' in front of its digits",
            ),
            examples = listOf(
                Example("020 7946 0018", "+442079460018"),
                Example("+44 20 7946 0018", "+442079460018"),
                Example("0044 20 7946 0018", "+442079460018"),
                Example("(020) 7946-0018", "+442079460018"),
                Example("+1 (415) 555-0100", "+14155550100"),
            ),
            since = "3.0.0",
            equates = "one number in its national, international and punctuated spellings",
        ),
        Entry(
            name = "name-v1", kind = MaskKinds.NAME,
            summary = "Unicode-compatibility-normalizes a name, collapses whitespace and lowercases it.",
            rules = listOf(
                "Unicode NFKC (compatibility characters such as ligatures and full-width letters become plain ones)",
                "trim, and collapse every run of whitespace to one space",
                "lowercase",
            ),
            examples = listOf(
                Example("  Ada   LOVELACE ", "ada lovelace"),
                Example("ﬁnn Doe", "finn doe"),
                Example("Ｊａｎｅ", "jane"),
            ),
            since = "3.0.0",
            equates = "one name typed with different spacing, case or compatibility characters; accents are kept",
        ),
        Entry(
            name = "text-v1", kind = MaskKinds.TEXT,
            summary = "The value unchanged.",
            rules = listOf("none: the value's text is hashed as it is"),
            examples = listOf(Example(" As Is ", " As Is ")),
            since = "3.0.0",
            equates = "only identical texts",
        ),
    )

    private val byName = entries.associateBy { it.name }

    fun entry(name: String): Entry? = byName[name]

    /** Normalizers the code has that the catalogue does not describe, and entries the code lacks. */
    fun undocumented(): Set<String> = Normalizers.names - byName.keys

    fun unknown(): Set<String> = byName.keys - Normalizers.names

    /** Every example whose output the named normalizer does not produce, as "name: input -> got, want". */
    fun verify(): List<String> = entries.flatMap { e ->
        val n = runCatching { Normalizers.named(e.name) }.getOrNull() ?: return@flatMap listOf("${e.name}: no such normalizer")
        e.examples.mapNotNull { x ->
            val got = n.normalize(x.input)
            if (got == x.output) null else "${e.name}: '${x.input}' -> '$got', documented '${x.output}'"
        }
    }

    /** The catalogue as `cdcctl policy normalizers` prints it. */
    fun render(): String = buildString {
        for (e in entries) {
            append("${e.name}  (${e.kind}, since ${e.since})")
            if (Normalizers.DEFAULTS[e.kind] == e.name) append("  [code default for ${e.kind}]")
            append('\n')
            append("  ${e.summary}\n")
            for ((i, r) in e.rules.withIndex()) append("  ${i + 1}. $r\n")
            for (x in e.examples) append("  '${x.input}' -> '${x.output}'\n")
            append("  hashes alike: ${e.equates}\n\n")
        }
        append("Which normalizer each mask kind uses is the warehouse's meta.mask_settings (ADR 0005);\n")
        append("the code defaults apply only where it has no row. Never change a normalizer: add a new name.\n")
    }
}
