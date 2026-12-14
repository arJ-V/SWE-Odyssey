package com.fernbrook.cdc.core

/**
 * Arithmetic on WAL positions. An LSN is a byte offset into the WAL, so the difference of two is a
 * byte count (what `pg_wal_lsn_diff` returns) and an LSN plus bytes is another LSN. Positions are
 * unsigned 64-bit values; the warehouse's `BIGINT` columns hold them as signed, which is the same
 * bits and, for any position a real cluster reaches, the same number.
 */
object LsnMath {
    /** Bytes from [from] to [to]; negative when [to] is before [from] (`pg_wal_lsn_diff(to, from)`). */
    fun diff(to: Lsn, from: Lsn): Long {
        val d = to.value - from.value
        val cmp = to.compareTo(from)
        if (cmp > 0 && d < 0 || cmp < 0 && d > 0) throw ArithmeticException("$from .. $to is too far apart for a byte count")
        return d
    }

    /** [lsn] moved by [bytes]; refuses to wrap below 0/0 or above FFFFFFFF/FFFFFFFF. */
    fun plus(lsn: Lsn, bytes: Long): Lsn {
        val v = lsn.value + bytes
        val wrapped = if (bytes >= 0) java.lang.Long.compareUnsigned(v, lsn.value) < 0 else java.lang.Long.compareUnsigned(v, lsn.value) > 0
        if (wrapped) throw ArithmeticException("$lsn ${if (bytes >= 0) "+" else "-"} ${Math.abs(bytes)} byte(s) is outside the WAL's range")
        return Lsn(v)
    }

    /** The earlier of two positions ([Lsn.max] is the later). */
    fun min(a: Lsn, b: Lsn): Lsn = if (a <= b) a else b

    /** `%X/%08X`: the low half padded, as `pg_waldump` prints positions; [Lsn.toString] is the server's `%X/%X`. */
    fun padded(lsn: Lsn): String = "%X/%08X".format(lsn.value ushr 32, lsn.value and 0xFFFFFFFFL)
}

operator fun Lsn.plus(bytes: Long): Lsn = LsnMath.plus(this, bytes)

operator fun Lsn.minus(bytes: Long): Lsn = LsnMath.plus(this, -bytes)

/** Bytes from [other] to this position (`pg_wal_lsn_diff(this, other)`). */
fun Lsn.bytesAfter(other: Lsn): Long = LsnMath.diff(this, other)

/**
 * A stretch of WAL: positions at or after [start] and before [end]. Used for "WAL a slot holds"
 * (restart_lsn to the current insert position) and "WAL a batch covered"; a range says how long
 * it is and which segment files it touches, nothing about what is in it.
 */
data class LsnRange(val start: Lsn, val end: Lsn) {
    init {
        require(start <= end) { "range end $end is before its start $start" }
    }

    val bytes: Long get() = LsnMath.diff(end, start)
    val isEmpty: Boolean get() = start == end

    operator fun contains(lsn: Lsn): Boolean = lsn >= start && lsn < end

    override fun toString(): String = "[$start, $end)"
}

/**
 * The cluster's WAL geometry: segment size (`wal_segment_size`, chosen at initdb: 16 MB by
 * default, any power of two from 1 MB to 1 GB), page size (`wal_block_size`, 8 kB) and timeline.
 * Segment file names depend on all three, so they come from the cluster, never from a constant.
 */
data class WalGeometry(val segmentSize: Long = 16L * 1024 * 1024, val pageSize: Int = 8192, val timeline: Int = 1) {
    init {
        require(segmentSize >= 1L shl 20 && segmentSize <= 1L shl 30 && java.lang.Long.bitCount(segmentSize) == 1) {
            "wal_segment_size must be a power of two from 1MB to 1GB, not $segmentSize"
        }
        require(pageSize > 0 && Integer.bitCount(pageSize) == 1) { "wal_block_size must be a power of two" }
        require(timeline >= 1) { "timelines start at 1" }
    }

    /** Segments per 4 GB "xlogid": the middle part of a segment file name counts these. */
    private val segmentsPerId: Long get() = 0x100000000L / segmentSize

    fun segmentNumber(lsn: Lsn): Long = java.lang.Long.divideUnsigned(lsn.value, segmentSize)

    fun segmentStart(lsn: Lsn): Lsn = Lsn(segmentNumber(lsn) * segmentSize)

    fun offsetInSegment(lsn: Lsn): Long = java.lang.Long.remainderUnsigned(lsn.value, segmentSize)

    fun pageStart(lsn: Lsn): Lsn = Lsn(lsn.value - java.lang.Long.remainderUnsigned(lsn.value, pageSize.toLong()))

    /** The WAL file holding [lsn]: `TTTTTTTTXXXXXXXXYYYYYYYY` as in `pg_walfile_name`. */
    fun segmentFileName(lsn: Lsn): String {
        val seg = segmentNumber(lsn)
        return "%08X%08X%08X".format(timeline, seg / segmentsPerId, seg % segmentsPerId)
    }

    /** The first position of a segment file, from its name (the inverse of [segmentFileName]). */
    fun segmentFileStart(name: String): Lsn {
        require(name.length == 24 && name.all { it.isDigit() || it in 'A'..'F' }) { "not a WAL segment file name: $name" }
        val id = name.substring(8, 16).toLong(16)
        val seg = name.substring(16, 24).toLong(16)
        require(seg < segmentsPerId) { "$name: segment part over ${segmentsPerId - 1} for ${WalSizes.pretty(segmentSize)} segments" }
        return Lsn((id * segmentsPerId + seg) * segmentSize)
    }

    /** How many segment files [range] touches: the WAL the server must keep to serve it. */
    fun segmentsSpanned(range: LsnRange): Long {
        if (range.isEmpty) return 0
        return segmentNumber(LsnMath.plus(range.end, -1)) - segmentNumber(range.start) + 1
    }

    companion object {
        /** From the text `SHOW wal_segment_size` and `SHOW wal_block_size` print (`16MB`, `8192`). */
        fun fromSettings(walSegmentSize: String, walBlockSize: String = "8192", timeline: Int = 1): WalGeometry =
            WalGeometry(WalSizes.parse(walSegmentSize), WalSizes.parse(walBlockSize).toInt(), timeline)
    }
}

/**
 * WAL a replication slot keeps the server from removing: from its `restart_lsn` to the current
 * insert position. [behind] is how far its confirmed position trails, which is what a consumer
 * still has to read; [retained] is what the server holds on disk for it, which is usually more,
 * since restart_lsn trails confirmed_flush by the oldest transaction still open at that point.
 */
data class SlotRetention(val retained: LsnRange, val behind: LsnRange?, val segments: Long) {
    fun describe(): String = buildString {
        append("retains ${WalSizes.pretty(retained.bytes)} ($segments segment file(s)) from ${retained.start}")
        behind?.let { append(", confirmed ${WalSizes.pretty(it.bytes)} behind") }
    }

    companion object {
        /**
         * [restart] and [confirmed] as `pg_replication_slots` shows them (either may be null for a
         * slot never used), [current] as `pg_current_wal_lsn()` returns it.
         */
        fun of(restart: Lsn?, confirmed: Lsn?, current: Lsn, geometry: WalGeometry): SlotRetention? {
            val start = restart ?: return null
            val retained = LsnRange(LsnMath.min(start, current), current)
            val behind = confirmed?.let { LsnRange(LsnMath.min(it, current), current) }
            return SlotRetention(retained, behind, geometry.segmentsSpanned(retained))
        }
    }
}

/** Byte counts as the server prints and parses them (`pg_size_pretty`, configuration units). */
object WalSizes {
    private data class SizeUnit(val name: String, val limit: Long, val round: Boolean, val bits: Int)

    private val units = listOf(
        SizeUnit("bytes", 10L * 1024, false, 0),
        SizeUnit("kB", 20L * 1024 - 1, true, 10),
        SizeUnit("MB", 20L * 1024 - 1, true, 20),
        SizeUnit("GB", 20L * 1024 - 1, true, 30),
        SizeUnit("TB", 20L * 1024 - 1, true, 40),
        SizeUnit("PB", 20L * 1024 - 1, true, 50),
    )

    /**
     * `pg_size_pretty(bigint)`, exactly: bytes below 10 kB, then each unit while the value is below
     * about 10 of the next (so 9 MB prints as `9216 kB`), halves rounded away from zero.
     */
    fun pretty(bytes: Long): String {
        var size = bytes
        for ((i, unit) in units.withIndex()) {
            val abs = if (size < 0) -size else size
            if (i == units.lastIndex || abs < unit.limit) {
                if (unit.round) size = halfRounded(size)
                return "$size ${unit.name}"
            }
            val next = units[i + 1]
            val shift = next.bits - unit.bits - (if (next.round) 1 else 0) + (if (unit.round) 1 else 0)
            size /= 1L shl shift
        }
        error("unreachable")
    }

    private fun halfRounded(x: Long): Long = (x + if (x < 0) -1 else 1) / 2

    /** A memory or size setting's text (`16MB`, `1GB`, `8kB`, `8192`) in bytes. */
    fun parse(text: String): Long {
        val m = Regex("\\s*(\\d+)\\s*(B|bytes|kB|MB|GB|TB)?\\s*").matchEntire(text)
            ?: throw IllegalArgumentException("not a size: '$text'")
        val n = m.groupValues[1].toLong()
        val factor = when (m.groupValues[2]) {
            "", "B", "bytes" -> 1L
            "kB" -> 1L shl 10
            "MB" -> 1L shl 20
            "GB" -> 1L shl 30
            else -> 1L shl 40
        }
        return Math.multiplyExact(n, factor)
    }
}
