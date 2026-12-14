package com.fernbrook.cdc.cli

import com.fernbrook.cdc.app.BridgeContext
import com.fernbrook.cdc.bootstrap.BootstrapOps
import com.fernbrook.cdc.bootstrap.Resync
import com.fernbrook.cdc.warehouse.OpRegistry
import com.fernbrook.cdc.warehouse.Warehouse
import java.nio.file.Files

/** The op kinds deploy can run (ADR 0008). Each module that provides kinds registers them here. */
fun opRegistry(context: BridgeContext, warehouse: Warehouse): OpRegistry {
    val registry = OpRegistry()
    val masker by lazy { context.masker(warehouse) }
    BootstrapOps.register(registry) { Resync(context.source, warehouse, context.policy, masker, context.config.slot) }
    return registry
}

/** True when a bridge process for this working tree is alive. */
fun bridgeRunning(context: BridgeContext): Boolean {
    val pidFile = context.locations.pidFile
    if (!Files.exists(pidFile)) return false
    val pid = Files.readString(pidFile).trim().toLongOrNull() ?: return false
    return ProcessHandle.of(pid).map { it.isAlive }.orElse(false)
}

fun requireBridgeStopped(context: BridgeContext) {
    if (bridgeRunning(context)) throw CommandFailed("the bridge is running and owns the warehouse: `cdcctl stop` first")
}

/** The java command that starts this same build (the bridge, a child cdcctl). */
fun javaCommand(mainClass: String, vararg args: String, jvm: List<String> = emptyList()): List<String> {
    val java = ProcessHandle.current().info().command().orElse("java")
    return listOf(java, "-Xmx512m", "-XX:+UseSerialGC") + jvm + listOf("-cp", System.getProperty("java.class.path"), mainClass) + args
}
