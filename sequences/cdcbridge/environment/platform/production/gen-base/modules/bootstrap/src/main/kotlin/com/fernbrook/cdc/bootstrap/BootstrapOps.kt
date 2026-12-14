package com.fernbrook.cdc.bootstrap

import com.fernbrook.cdc.warehouse.OpRegistry

/** Registers the op kinds this module provides (ADR 0008's op table). */
object BootstrapOps {
    fun register(registry: OpRegistry, resync: () -> Resync) {
        registry.register("resync", "re-read rows of `tables` from the source through the applier; optional `where`") { step, log ->
            val tables = step.params.strings("tables").ifEmpty { listOf(step.params.string("table")) }
            val where = step.params.stringOrNull("where")
            for (t in tables) log("resync $t: ${resync().table(t, where)} row(s)")
        }
        registry.register("bootstrap", "initial load of `tables` (their raw tables must be empty)") { step, log ->
            for (t in step.params.strings("tables").ifEmpty { listOf(step.params.string("table")) }) {
                log("bootstrap $t: ${resync().bootstrap(t)} row(s)")
            }
        }
    }
}
