package com.fernbrook.cdc.apply

import org.slf4j.LoggerFactory

/**
 * Fault points (ADR 0015): `CDC_FAULT_POINT=<point>[:n]` kills the process (as `kill -9` would)
 * the nth time a batch reaches the point (default the first). The quarterly failover drill and
 * `cdcctl simulate-failover` use them.
 */
enum class FaultPoint(val label: String) {
    AFTER_RECEIVE("after-receive"),
    AFTER_APPLY("after-apply"),
    AFTER_COMMIT("after-commit"),
    AFTER_CONFIRM("after-confirm");

    companion object {
        fun parse(label: String): FaultPoint =
            entries.firstOrNull { it.label == label } ?: throw IllegalArgumentException(
                "unknown fault point '$label' (${entries.joinToString(", ") { it.label }})"
            )
    }
}

class FaultPoints(spec: String?) {
    private val log = LoggerFactory.getLogger(FaultPoints::class.java)
    private val point: FaultPoint?
    private val nth: Int
    private var seen = 0

    init {
        if (spec.isNullOrBlank()) {
            point = null; nth = 0
        } else {
            point = FaultPoint.parse(spec.substringBefore(':'))
            nth = spec.substringAfter(':', "1").toInt()
        }
    }

    val armed: Boolean get() = point != null

    fun reach(at: FaultPoint) {
        if (at != point) return
        seen++
        if (seen == nth) {
            log.warn("fault point {} reached ({}), killing the process", at.label, seen)
            System.err.println("cdcbridge: fault point ${at.label}:$nth reached, killing the process")
            System.err.flush()
            Runtime.getRuntime().halt(137)
        }
    }

    companion object {
        fun fromEnvironment(): FaultPoints = FaultPoints(System.getenv("CDC_FAULT_POINT"))
    }
}
