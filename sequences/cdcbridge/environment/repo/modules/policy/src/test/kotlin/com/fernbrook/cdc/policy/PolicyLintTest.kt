package com.fernbrook.cdc.policy

import com.fernbrook.cdc.core.PgTypes
import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.nio.file.Files
import java.nio.file.Path

class PolicyLintTest {
    @TempDir
    lateinit var dir: Path

    private fun repo(tables: String, catalog: String? = null, env: String? = "CDC_PUBLICATION=cdc_main\n"): Path {
        Files.writeString(dir.resolve("tables.yaml"), tables.trimIndent())
        if (catalog != null) {
            Files.createDirectories(dir.resolve("docs/warehouse"))
            Files.writeString(dir.resolve("docs/warehouse/catalog.yaml"), catalog.trimIndent())
        }
        if (env != null) {
            Files.createDirectories(dir.resolve("deploy"))
            Files.writeString(dir.resolve("deploy/bridge.env"), env)
        }
        return dir
    }

    private fun codes(report: LintReport) = report.issues.map { "${it.code} ${it.where}" }

    private val notes = """
        version: 3
        publication: cdc_main
        tables:
          notes:
            source: app.notes
            key: [id]
            owner: support
            columns:
              allow: [id, kind, created_at]
              hash:
                author_email: email
              redact: [body]
    """

    private val notesCatalog = """
        tables:
          raw.notes:
            owner: support
            personal: [author_email, body]
            columns:
              id: "id"
              kind: "kind"
              created_at: "when"
              author_email: "hashed"
              body: "redacted"
    """

    private fun col(name: String, oid: Int, notNull: Boolean = false, typmod: Int = -1, type: String = com.fernbrook.cdc.core.TypeModifiers.format(oid, typmod)) =
        SourceColumnShape(name, oid, typmod, type, notNull)

    private val notesAtSource = SourceRelationShape(
        "app.notes", "table",
        listOf(col("id", PgTypes.INT8, true), col("kind", PgTypes.TEXT, true), col("author_email", PgTypes.TEXT), col("body", PgTypes.TEXT),
            col("created_at", PgTypes.TIMESTAMPTZ, true)),
        listOf(UniqueKeyShape("notes_pkey", primary = true, columns = listOf("id"))),
    )

    @Test
    fun `the repository's own tables yaml lints clean`() {
        val report = PolicyLint(TestRepo.root()).run()
        report.issues.filter { it.severity != Severity.NOTE }.shouldBeEmpty()
        report.clean shouldBe true
        report.exitCode(strict = true) shouldBe 0
    }

    @Test
    fun `a consistent policy, catalog and source is clean`() {
        val report = PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(notesAtSource))
        report.issues.shouldBeEmpty()
        report.render() shouldBe "0 error(s), 0 warning(s), 0 note(s)\n"
    }

    @Test
    fun `a file that does not load is one finding`() {
        val report = PolicyLint(repo("version: 3\npublication: cdc_main\ntables:\n  x:\n    source: app.x\n    key: [id]\n    colums: {}\n")).run()
        codes(report) shouldContainExactly listOf("P100 tables.yaml")
        report.exitCode() shouldBe 1
    }

    @Test
    fun `every structural problem is reported, not just the first`() {
        val report = PolicyLint(repo("""
            version: 3
            publication: cdc_main
            tables:
              Bad-Name:
                source: notes
                key: []
                owner: support
              twice:
                source: app.t
                key: [id]
                columns:
                  allow: [id, a]
                  redact: [a]
                  hash:
                    id: email
                    b: postcode
              again:
                source: app.t
                key: [id]
                owner: support
                columns:
                  allow: [id]
        """)).run()
        codes(report) shouldContainExactly listOf(
            "P101 tables.yaml#Bad-Name", "P102 tables.yaml#Bad-Name", "P103 tables.yaml#Bad-Name",
            "P110 tables.yaml#again",
            "P111 tables.yaml#twice",
            "P104 tables.yaml#twice.a",
            "P106 tables.yaml#twice.b",
            "P104 tables.yaml#twice.id",
        )
        report.issues.first { it.code == "P104" && it.where.endsWith(".id") }.message shouldBe "allow and hash"
    }

    @Test
    fun `a key column that is masked is reported with its decision`() {
        val report = PolicyLint(repo("""
            version: 3
            publication: cdc_main
            tables:
              t:
                source: app.t
                key: [id, code]
                owner: support
                columns:
                  allow: [id]
                  hash:
                    code: text
        """)).run()
        report.issues.single().let {
            it.code shouldBe "P105"
            it.message shouldBe "key column is hash"
        }
    }

    @Test
    fun `the catalog is checked for tables, columns, personal data and owners`() {
        val loose = notes.replace("allow: [id, kind, created_at]", "allow: [id, kind, created_at, body, extra]")
            .replace("redact: [body]", "redact: []").replace("owner: support", "owner: finance")
        val report = PolicyLint(repo(loose, notesCatalog)).run()
        codes(report) shouldContainExactly listOf(
            "P203 tables.yaml#notes", "P202 tables.yaml#notes.body", "P201 tables.yaml#notes.extra",
        )
        PolicyLint(repo(notes, "tables:\n  raw.other:\n    columns: {}\n")).run().issues.map { it.code } shouldBe listOf("P200")
    }

    @Test
    fun `the publication is compared with the bridge's settings`() {
        val report = PolicyLint(repo(notes, notesCatalog, env = "# settings\nCDC_SLOT=s\nCDC_PUBLICATION=other_pub\n")).run()
        report.issues.single().message shouldBe "publication 'cdc_main', deploy/bridge.env has 'other_pub'"
    }

    @Test
    fun `source checks report columns without deciding them`() {
        val atSource = notesAtSource.copy(columns = notesAtSource.columns.filter { it.name != "kind" } + col("tags", PgTypes.TEXT_ARRAY))
        val report = PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(atSource))
        codes(report) shouldContainExactly listOf("P401 tables.yaml#notes.kind", "P404 tables.yaml#notes.tags")
        report.issues.first { it.code == "P404" }.message shouldBe "text[] column of app.notes is not decided; default-deny applies"
        report.clean shouldBe false
        report.exitCode() shouldBe 0
        report.exitCode(strict = true) shouldBe 1
        // The lint reads tables.yaml and never writes it.
        Files.readString(dir.resolve("tables.yaml")) shouldBe notes.trimIndent()
    }

    @Test
    fun `keys must be a unique key of the source`() {
        val noPk = notesAtSource.copy(uniqueKeys = emptyList())
        codes(PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(noPk))) shouldContainExactly listOf("P403 tables.yaml#notes")
        val nullableUnique = notesAtSource.copy(
            columns = notesAtSource.columns.map { if (it.name == "id") it.copy(notNull = false) else it },
            uniqueKeys = listOf(UniqueKeyShape("notes_id_uk", primary = false, columns = listOf("id"))),
        )
        codes(PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(nullableUnique))) shouldContainExactly listOf("P403 tables.yaml#notes")
        val notNullUnique = nullableUnique.copy(columns = notesAtSource.columns)
        PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(notNullUnique)).issues.shouldBeEmpty()
    }

    @Test
    fun `missing relations, views and missing key columns`() {
        codes(PolicyLint(repo(notes, notesCatalog)).run(SourceShapes { null })) shouldContainExactly listOf("P400 tables.yaml#notes")
        codes(PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(notesAtSource.copy(kind = "view")))) shouldContainExactly listOf("P408 tables.yaml#notes")
        val noId = notesAtSource.copy(columns = notesAtSource.columns.filter { it.name != "id" })
        codes(PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(noId))) shouldContainExactly listOf("P402 tables.yaml#notes.id")
    }

    @Test
    fun `column types the warehouse handles differently are pointed out`() {
        val typed = notesAtSource.copy(columns = listOf(
            col("id", PgTypes.INT8, true), col("kind", PgTypes.INTERVAL), col("created_at", PgTypes.NUMERIC, typmod = com.fernbrook.cdc.core.TypeModifiers.numericTypmod(40, 2)),
            col("author_email", PgTypes.TIMESTAMPTZ), col("body", PgTypes.TEXT),
        ))
        val report = PolicyLint(repo(notes, notesCatalog)).run(SourceShapes.of(typed))
        codes(report) shouldContainExactly listOf(
            "P405 tables.yaml#notes.author_email", "P407 tables.yaml#notes.created_at", "P406 tables.yaml#notes.kind",
        )
        report.issues.first { it.code == "P407" }.message shouldBe "numeric(40,2): the warehouse column is DECIMAL(38,2)"
        report.issues.first { it.code == "P406" }.message shouldBe "interval: the warehouse column is VARCHAR"
    }

    @Test
    fun `hash text stability by type`() {
        PolicyLint.hashTextStable(PgTypes.TEXT) shouldBe true
        PolicyLint.hashTextStable(PgTypes.DATE) shouldBe true
        PolicyLint.hashTextStable(PgTypes.INTERVAL) shouldBe true
        PolicyLint.hashTextStable(PgTypes.BOOL) shouldBe false
        PolicyLint.hashTextStable(PgTypes.TIMESTAMPTZ) shouldBe false
        PolicyLint.hashTextStable(PgTypes.BPCHAR) shouldBe false
        PolicyLint.hashTextStable(PgTypes.TEXT_ARRAY) shouldBe false
    }

    @Test
    fun `every rule explains itself and names an ADR that exists`() {
        val adrDir = TestRepo.root().resolve("docs/adr")
        val adrs = if (Files.isDirectory(adrDir)) Files.list(adrDir).use { s -> s.map { it.fileName.toString().take(4) }.toList().toSet() } else null
        for (r in LintRules.all) {
            // The image's warm build copies only what the build reads (no docs/).
            if (adrs != null) (r.adr in adrs) shouldBe true
            LintRules.explain(r.code.lowercase()) shouldContain r.title
        }
        LintRules.all.map { it.code }.toSet().size shouldBe LintRules.all.size
        LintRules.explain("P404") shouldContain "does not decide it"
    }
}
