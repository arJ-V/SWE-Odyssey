package com.fernbrook.cdc.policy

import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test

class NormalizerCatalogueTest {
    @Test
    fun `the normalizer catalogue matches the normalizers`() {
        NormalizerCatalogue.undocumented().shouldBeEmpty()
        NormalizerCatalogue.unknown().shouldBeEmpty()
        NormalizerCatalogue.verify().shouldBeEmpty()
        for (kind in MaskKinds.ALL) {
            NormalizerCatalogue.entries.any { it.kind == kind } shouldBe true
            NormalizerCatalogue.entry(Normalizers.DEFAULTS.getValue(kind))!!.kind shouldBe kind
        }
    }

    @Test
    fun `the catalogue's versions are releases in the changelog`() {
        val path = TestRepo.root().resolve("CHANGELOG.md")
        assumeTrue(java.nio.file.Files.isRegularFile(path), "the image's warm build copies only what the build reads")
        val changelog = java.nio.file.Files.readString(path)
        for (e in NormalizerCatalogue.entries) changelog shouldContain "## ${e.since} "
    }

    @Test
    fun `the rendered catalogue names the defaults and where the settings live`() {
        val text = NormalizerCatalogue.render()
        text shouldContain "e164-v1  (phone, since 3.0.0)  [code default for phone]"
        text shouldContain "'020 7946 0018' -> '+442079460018'"
        text shouldContain "meta.mask_settings"
    }

    @Test
    fun `the repository's catalog loads with its personal lists`() {
        val catalog = WarehouseCatalog.load(TestRepo.root())
        assumeTrue(catalog != null, "the image's warm build copies only what the build reads")
        catalog!!
        val policy = TablesLoader.load(TestRepo.root())
        for (name in policy.tables.keys) (catalog.raw(name) != null) shouldBe true
        catalog.names.any { it.startsWith("raw.") } shouldBe true
    }
}
