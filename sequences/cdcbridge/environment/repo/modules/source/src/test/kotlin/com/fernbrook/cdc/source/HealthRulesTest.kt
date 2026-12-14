package com.fernbrook.cdc.source

import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test
import java.nio.file.Files

class HealthRulesTest {
    @Test
    fun `codes are unique, sorted and in their families`() {
        val codes = HealthRules.all.map { it.code }
        codes shouldContainExactly codes.distinct().sorted()
        codes.filter { !Regex("S[1-5]\\d\\d").matches(it) }.shouldBeEmpty()
    }

    @Test
    fun `every rule says why and where to read more`() {
        for (r in HealthRules.all) {
            r.title.isNotBlank() shouldBe true
            r.why.endsWith(".") shouldBe true
            r.reference.isNotBlank() shouldBe true
        }
    }

    @Test
    fun `rules that cite an ADR, runbook or postmortem cite one that exists`() {
        val root = TestRepo.root()
        val docs = root.resolve("docs")
        assumeTrue(Files.isDirectory(docs), "docs/ is not in this build's tree")
        val adrs = Files.list(docs.resolve("adr")).use { s -> s.map { it.fileName.toString() }.toList() }
        val postmortems = Files.list(docs.resolve("postmortems")).use { s -> s.map { it.fileName.toString() }.toList() }
        for (r in HealthRules.all) {
            Regex("ADR (\\d{4})").find(r.why + " " + r.reference)?.let { m ->
                adrs.any { it.startsWith(m.groupValues[1]) } shouldBe true
            }
            Regex("postmortem (\\d{4}-\\d{2})").find(r.reference)?.let { m ->
                postmortems.any { it.startsWith(m.groupValues[1]) } shouldBe true
            }
        }
    }

    @Test
    fun `every code the checks emit has a rule, and every rule is emitted somewhere`() {
        val file = TestRepo.root().resolve("modules/source/src/main/kotlin/com/fernbrook/cdc/source/SourceHealth.kt")
        val emitted = Regex("add\\(\"(S\\d{3})\"").findAll(Files.readString(file)).map { it.groupValues[1] }.toSet()
        emitted.filter { code -> HealthRules.all.none { it.code == code } }.shouldBeEmpty()
        HealthRules.all.map { it.code }.filter { it !in emitted }.shouldBeEmpty()
    }

    @Test
    fun `explain answers a code in any case, and lists the codes for an unknown one`() {
        val text = HealthRules.explain("s302")
        text shouldContain "S302 (warning): table in tables.yaml is not published"
        text shouldContain "See: ADR 0007"
        HealthRules.explain("S999") shouldContain "S101, S102"
        HealthRules.list().lines().size shouldBe HealthRules.all.size
    }

    @Test
    fun `a finding takes its rule's severity`() {
        HealthRules.finding("S401", "app.x", "m").severity shouldBe HealthRules.rule("S401").severity
        HealthRules.finding("S104", "s", "m").render() shouldBe "note    S104  s: m"
        shouldThrow<IllegalArgumentException> { HealthRules.finding("S000", "x", "y") }
    }
}
