package com.fernbrook.cdc.observe

import com.fernbrook.cdc.core.WalSizes
import com.fernbrook.cdc.source.PrettyJson

/**
 * `cdcctl lag` without `--history`: how far each slot's confirmed position is behind the source's
 * current WAL position, now. The text is what `lag` has always printed (scripts and the lag
 * runbook read it); `--pretty` adds sizes as `pg_size_pretty` prints them, and `--json` gives the
 * same rows for scripts.
 */
object CurrentLag {
    fun text(view: SourceView, pretty: Boolean = false): String = buildString {
        append("source at ${view.currentWal}\n")
        for (s in view.slots.sortedBy { it.name }) {
            val behind = s.behind(view.currentWal)
            append(s.name).append(": ")
            append(behind?.let { if (pretty) "${WalSizes.pretty(it)} behind" else "$it byte(s) behind" } ?: "no confirmed position")
            if (s.active) append(" (active)")
            append('\n')
        }
    }

    fun json(view: SourceView, bridgeSlot: String): String = PrettyJson.write(
        linkedMapOf(
            "source_wal" to view.currentWal.toString(),
            "slots" to view.slots.sortedBy { it.name }.map { s ->
                linkedMapOf(
                    "slot" to s.name,
                    "role" to s.role(bridgeSlot).label,
                    "confirmed" to s.confirmedFlush?.toString(),
                    "lag_bytes" to s.behind(view.currentWal),
                    "active" to s.active,
                )
            },
        ),
    )
}
