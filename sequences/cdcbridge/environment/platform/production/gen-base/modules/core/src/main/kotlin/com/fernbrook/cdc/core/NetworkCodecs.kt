package com.fernbrook.cdc.core

/**
 * An `inet` or `cidr` value: an IPv4 (4 bytes) or IPv6 (16 bytes) address and a netmask length.
 * A `cidr` is a network: no bits may be set to the right of its mask. [toString] prints what
 * `inet_out` / `cidr_out` print: `inet` omits a full-length mask, `cidr` always shows it.
 */
class PgInet(address: ByteArray, val prefix: Int, val isCidr: Boolean) {
    private val bytes: ByteArray = address.copyOf()

    init {
        require(bytes.size == 4 || bytes.size == 16) { "an address has 4 or 16 bytes, not ${bytes.size}" }
        require(prefix in 0..maxPrefix) { "netmask length $prefix is out of range for IPv$family" }
        if (isCidr) {
            for (bit in prefix until maxPrefix) {
                require((bytes[bit / 8].toInt() and (0x80 ushr (bit % 8))) == 0) { "${render()}/$prefix has bits set to the right of the mask" }
            }
        }
    }

    val address: ByteArray get() = bytes.copyOf()
    val family: Int get() = if (bytes.size == 4) 4 else 6
    val maxPrefix: Int get() = bytes.size * 8

    override fun equals(other: Any?): Boolean =
        other is PgInet && other.prefix == prefix && other.isCidr == isCidr && other.bytes.contentEquals(bytes)

    override fun hashCode(): Int = (bytes.contentHashCode() * 31 + prefix) * 31 + isCidr.hashCode()

    override fun toString(): String = if (!isCidr && prefix == maxPrefix) render() else "${render()}/$prefix"

    private fun render(): String =
        if (bytes.size == 4) bytes.joinToString(".") { (it.toInt() and 0xFF).toString() } else NetworkCodecs.formatIpv6(bytes)
}

/** A MAC address, 6 bytes (`macaddr`) or 8 bytes (`macaddr8`), printed `08:00:2b:01:02:03`. */
class PgMacAddress(bytes: ByteArray) {
    private val bytes: ByteArray = bytes.copyOf()

    init {
        require(bytes.size == 6 || bytes.size == 8) { "a MAC address has 6 or 8 bytes, not ${bytes.size}" }
    }

    val octets: ByteArray get() = bytes.copyOf()

    override fun equals(other: Any?): Boolean = other is PgMacAddress && other.bytes.contentEquals(bytes)
    override fun hashCode(): Int = bytes.contentHashCode()
    override fun toString(): String = bytes.joinToString(":") { "%02x".format(it.toInt() and 0xFF) }
}

/**
 * `inet`, `cidr`, `macaddr` and `macaddr8` from their text forms. Addresses are parsed as literals
 * only: nothing here resolves a host name (`java.net.InetAddress.getByName` would).
 */
object NetworkCodecs {
    class NetworkFormatException(message: String) : IllegalArgumentException(message)

    fun inet(text: String): PgInet = parse(text, cidr = false)

    fun cidr(text: String): PgInet = parse(text, cidr = true)

    fun macaddr(text: String): PgMacAddress = mac(text, 6)

    fun macaddr8(text: String): PgMacAddress = mac(text, 8)

    private fun parse(text: String, cidr: Boolean): PgInet {
        val t = text.trim()
        val slash = t.indexOf('/')
        val addressText = if (slash < 0) t else t.substring(0, slash)
        val bytes = if (addressText.contains(':')) ipv6(addressText, text) else ipv4(addressText, text, allowShort = cidr)
        val prefix = if (slash < 0) {
            if (cidr && bytes.size == 4) classfulPrefix(addressText) else bytes.size * 8
        } else {
            t.substring(slash + 1).toIntOrNull() ?: fail(text, "bad netmask length")
        }
        return try {
            PgInet(bytes, prefix, cidr)
        } catch (e: IllegalArgumentException) {
            fail(text, e.message ?: "invalid")
        }
    }

    /** `cidr` input without a mask takes as many octets as were written (`10.1` is `10.1.0.0/16`). */
    private fun classfulPrefix(addressText: String): Int = addressText.split('.').size * 8

    private fun ipv4(s: String, text: String, allowShort: Boolean): ByteArray {
        val parts = s.split('.')
        if (parts.size != 4 && !(allowShort && parts.size in 1..3)) fail(text, "an IPv4 address has four parts")
        val out = ByteArray(4)
        for ((i, p) in parts.withIndex()) {
            if (p.isEmpty() || p.length > 3 || !p.all { it.isDigit() }) fail(text, "bad IPv4 part '$p'")
            val v = p.toInt()
            if (v > 255) fail(text, "IPv4 part $v is over 255")
            out[i] = v.toByte()
        }
        return out
    }

    private fun ipv6(s: String, text: String): ByteArray {
        val doubleColon = s.indexOf("::")
        if (doubleColon >= 0 && s.indexOf("::", doubleColon + 1) >= 0) fail(text, "'::' appears twice")
        fun groups(part: String): List<Int> {
            if (part.isEmpty()) return emptyList()
            val out = ArrayList<Int>()
            val pieces = part.split(':')
            for ((i, g) in pieces.withIndex()) {
                if (i == pieces.lastIndex && g.contains('.')) {
                    val v4 = ipv4(g, text, allowShort = false)
                    out += ((v4[0].toInt() and 0xFF) shl 8) or (v4[1].toInt() and 0xFF)
                    out += ((v4[2].toInt() and 0xFF) shl 8) or (v4[3].toInt() and 0xFF)
                } else {
                    if (g.isEmpty() || g.length > 4) fail(text, "bad IPv6 group '$g'")
                    out += g.toIntOrNull(16) ?: fail(text, "bad IPv6 group '$g'")
                }
            }
            return out
        }
        val head: List<Int>
        val tail: List<Int>
        if (doubleColon >= 0) {
            head = groups(s.substring(0, doubleColon))
            tail = groups(s.substring(doubleColon + 2))
            if (head.size + tail.size > 7) fail(text, "too many groups around '::'")
        } else {
            head = groups(s)
            tail = emptyList()
            if (head.size != 8) fail(text, "an IPv6 address has eight groups")
        }
        val all = head + List(8 - head.size - tail.size) { 0 } + tail
        val out = ByteArray(16)
        for ((i, g) in all.withIndex()) {
            out[2 * i] = (g shr 8).toByte()
            out[2 * i + 1] = g.toByte()
        }
        return out
    }

    /**
     * RFC 5952 text, as the server prints IPv6: lowercase, leading zeros dropped, the longest run of
     * two or more zero groups (the first, on a tie) written `::`, and an IPv4-mapped address
     * (`::ffff:a.b.c.d`) with its last 32 bits dotted.
     */
    fun formatIpv6(bytes: ByteArray): String {
        require(bytes.size == 16)
        val g = IntArray(8) { ((bytes[2 * it].toInt() and 0xFF) shl 8) or (bytes[2 * it + 1].toInt() and 0xFF) }
        val mapped = g.take(5).all { it == 0 } && g[5] == 0xFFFF
        val groupCount = if (mapped) 6 else 8
        var bestStart = -1
        var bestLen = 1
        var i = 0
        while (i < groupCount) {
            if (g[i] == 0) {
                var j = i
                while (j < groupCount && g[j] == 0) j++
                if (j - i > bestLen) { bestStart = i; bestLen = j - i }
                i = j
            } else i++
        }
        val sb = StringBuilder()
        i = 0
        while (i < groupCount) {
            if (i == bestStart) {
                sb.append(if (i == 0) "::" else ":")
                i += bestLen
                continue
            }
            sb.append(Integer.toHexString(g[i]))
            if (i < groupCount - 1) sb.append(':')
            i++
        }
        if (mapped) {
            if (!sb.endsWith(":")) sb.append(':')
            sb.append((bytes[12].toInt() and 0xFF)).append('.').append(bytes[13].toInt() and 0xFF).append('.')
                .append(bytes[14].toInt() and 0xFF).append('.').append(bytes[15].toInt() and 0xFF)
        }
        return sb.toString()
    }

    private fun mac(text: String, size: Int): PgMacAddress {
        val hex = text.trim().filter { it != ':' && it != '-' && it != '.' }
        if (hex.length != size * 2 || !hex.all { it.isDigit() || it.lowercaseChar() in 'a'..'f' }) {
            fail(text, "expected $size hexadecimal octets")
        }
        return PgMacAddress(ByteArray(size) { hex.substring(2 * it, 2 * it + 2).toInt(16).toByte() })
    }

    private fun fail(text: String, message: String): Nothing =
        throw NetworkFormatException("invalid network value '${text.take(50)}': $message")
}
