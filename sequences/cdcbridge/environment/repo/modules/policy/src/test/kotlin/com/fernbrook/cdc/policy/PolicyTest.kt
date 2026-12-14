package com.fernbrook.cdc.policy

import com.fernbrook.cdc.testkit.TestRepo
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldMatch
import org.junit.jupiter.api.Test

class PolicyTest {
    @Test
    fun `the repository's tables yaml loads`() {
        val policy = TablesLoader.load(TestRepo.root())
        policy.table("support_tickets").decide("requester_email") shouldBe Decision.Hash("email")
        policy.table("support_tickets").decide("not_listed") shouldBe Decision.Redact
    }

    @Test
    fun `hashes are hex hmac of the normalized value`() {
        val masker = Masker(mapOf(1 to "k1".toByteArray()), MaskSettings(1, mapOf("email" to "email-v2")))
        val a = masker.hash("email", " Jane.Doe+shop@Example.COM ")
        val b = masker.hash("email", "jane.doe@example.com")
        a shouldBe b
        a!! shouldMatch Regex("[0-9a-f]{64}")
    }

    @Test
    fun `phone numbers normalize to E164`() {
        Normalizers.named("e164-v1").normalize("020 7946 0018") shouldBe "+442079460018"
        Normalizers.named("e164-v1").normalize("+44 20 7946 0018") shouldBe "+442079460018"
    }
}
