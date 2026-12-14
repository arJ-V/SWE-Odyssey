package com.fernbrook.cdc.policy

import com.fernbrook.cdc.testkit.TestMasks
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

/** The house keyed hash (ADR 0005) and what each decision leaves of a value. */
class MaskerTest {
    @Test
    fun `the hash is hex HMAC-SHA256 of the normalized value under the current key`() {
        // the widely published example: HMAC-SHA256 of "The quick brown fox jumps over the lazy dog" under "key"
        val masker = Masker(mapOf(1 to "key".toByteArray()), MaskSettings.DEFAULT)
        masker.hash(MaskKinds.TEXT, "The quick brown fox jumps over the lazy dog") shouldBe
            "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8"
    }

    @Test
    fun `the key version in force picks the key`() {
        val v1 = TestMasks.masker()
        val v2 = TestMasks.masker(MaskSettings(2, Normalizers.DEFAULTS))
        v1.hash("email", "a@inbox.test") shouldNotBe v2.hash("email", "a@inbox.test")
        shouldThrow<PolicyException> { TestMasks.masker(MaskSettings(3, Normalizers.DEFAULTS)).hash("email", "a@inbox.test") }
            .message shouldContain "CDC_MASK_KEY_V3"
    }

    @Test
    fun `values that normalize alike hash alike`() {
        val m = TestMasks.masker()
        m.hash("email", "Ana@Inbox.TEST") shouldBe m.hash("email", "ana@inbox.test")
        m.hash("phone", "+353 21 555 0142") shouldBe m.hash("phone", "00353215550142")
        m.hash("name", "  Ana   Byrne ") shouldBe m.hash("name", "ana byrne")
        m.hash("text", "Ana") shouldNotBe m.hash("text", "ana")
        m.hash("email", null) shouldBe null
    }

    @Test
    fun `each decision leaves what ADR 0004 says`() {
        val m = TestMasks.masker()
        m.apply(Decision.Allow, 42L) shouldBe 42L
        m.apply(Decision.Hash("email"), "a@inbox.test") shouldBe m.hash("email", "a@inbox.test")
        m.apply(Decision.Redact, "secret") shouldBe null
        m.apply(Decision.Exclude, "secret") shouldBe null
        m.apply(Decision.Hash("email"), null) shouldBe null
    }

    @Test
    fun `keys come from CDC_MASK_KEY_Vn variables only`() {
        val keys = Masker.keysFromEnvironment(mapOf("CDC_MASK_KEY_V1" to "one", "CDC_MASK_KEY_V12" to "twelve", "CDC_MASK_KEY" to "x", "PGPASSWORD" to "y"))
        keys.keys shouldBe setOf(1, 12)
        String(keys.getValue(12)) shouldBe "twelve"
    }
}
