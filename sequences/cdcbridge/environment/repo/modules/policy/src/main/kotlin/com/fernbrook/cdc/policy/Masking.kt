package com.fernbrook.cdc.policy

import java.text.Normalizer as JavaNormalizer
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** A value normalizer, by its versioned name (`email-v2`). Normalizers never change once named. */
fun interface ValueNormalizer {
    fun normalize(value: String): String
}

object Normalizers {
    private val byName: Map<String, ValueNormalizer> = mapOf(
        "email-v1" to ValueNormalizer { it.lowercase() },
        "email-v2" to ValueNormalizer { emailV2(it) },
        "e164-v1" to ValueNormalizer { e164(it) },
        "name-v1" to ValueNormalizer { nameV1(it) },
        "text-v1" to ValueNormalizer { it },
    )

    /** The normalizer each mask kind used before `meta.mask_settings` existed. */
    val DEFAULTS: Map<String, String> = mapOf(
        MaskKinds.EMAIL to "email-v1",
        MaskKinds.PHONE to "e164-v1",
        MaskKinds.NAME to "name-v1",
        MaskKinds.TEXT to "text-v1",
    )

    fun named(name: String): ValueNormalizer =
        byName[name] ?: throw PolicyException("unknown normalizer '$name' (known: ${byName.keys.sorted()})")

    val names: Set<String> get() = byName.keys

    private fun emailV2(raw: String): String {
        val email = raw.trim().lowercase()
        val at = email.lastIndexOf('@')
        if (at <= 0) return email
        val local = email.substring(0, at).substringBefore('+')
        return local + email.substring(at)
    }

    /** E.164: `+` and digits. A national number (leading 0) is taken as UK (+44), as the shop's are. */
    private fun e164(raw: String): String {
        val trimmed = raw.trim()
        val digits = trimmed.filter { it.isDigit() }
        return when {
            trimmed.startsWith("+") -> "+$digits"
            digits.startsWith("00") -> "+" + digits.substring(2)
            digits.startsWith("0") -> "+44" + digits.substring(1)
            else -> "+$digits"
        }
    }

    private fun nameV1(raw: String): String =
        JavaNormalizer.normalize(raw, JavaNormalizer.Form.NFKC).trim().replace(Regex("\\s+"), " ").lowercase()
}

/**
 * The masking settings in force: the key version new hashes use and the normalizer for each mask
 * kind. Production keeps them in `meta.mask_keys` and `meta.mask_settings` (ADR 0005).
 */
data class MaskSettings(val keyVersion: Int, val normalizers: Map<String, String>) {
    fun normalizerFor(kind: String): String = normalizers[kind] ?: Normalizers.DEFAULTS.getValue(kind)

    companion object {
        val DEFAULT = MaskSettings(1, Normalizers.DEFAULTS)
    }
}

/**
 * The house keyed hash: `hex(hmac_sha256(key_vN, normalize(value)))` (ADR 0005, convention C3).
 * Keys come from the environment (`CDC_MASK_KEY_V1`, `CDC_MASK_KEY_V2`, ...), never from files.
 */
class Masker(private val keys: Map<Int, ByteArray>, val settings: MaskSettings) {
    fun hash(kind: String, value: Any?): String? {
        if (value == null) return null
        val text = value.toString()
        val normalized = Normalizers.named(settings.normalizerFor(kind)).normalize(text)
        val key = keys[settings.keyVersion]
            ?: throw PolicyException("mask key v${settings.keyVersion} is not set (CDC_MASK_KEY_V${settings.keyVersion})")
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(key, "HmacSHA256"))
        return mac.doFinal(normalized.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
    }

    /** The value a column gets in the warehouse under [decision]. */
    fun apply(decision: Decision, value: Any?): Any? = when (decision) {
        Decision.Allow -> value
        is Decision.Hash -> hash(decision.kind, value)
        Decision.Redact, Decision.Exclude -> null
    }

    companion object {
        fun keysFromEnvironment(env: Map<String, String> = System.getenv()): Map<Int, ByteArray> =
            env.entries.mapNotNull { (k, v) ->
                Regex("CDC_MASK_KEY_V(\\d+)").matchEntire(k)?.let { it.groupValues[1].toInt() to v.toByteArray() }
            }.toMap()
    }
}
