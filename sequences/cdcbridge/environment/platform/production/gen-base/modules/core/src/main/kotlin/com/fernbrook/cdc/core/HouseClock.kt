package com.fernbrook.cdc.core

import java.time.Instant

/**
 * The bridge's clock. `-Dcdc.now=<instant>` (or `CDC_NOW`) pins it, for tests and for replaying a
 * drill; nothing in production sets either.
 */
object HouseClock {
    fun now(): Instant {
        val pinned = System.getProperty("cdc.now") ?: System.getenv("CDC_NOW")
        return if (pinned.isNullOrBlank()) Instant.now() else Instant.parse(pinned)
    }
}
