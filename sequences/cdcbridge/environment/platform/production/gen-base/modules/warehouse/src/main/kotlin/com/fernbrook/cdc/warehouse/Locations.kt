package com.fernbrook.cdc.warehouse

import java.nio.file.Path

/** Where things live in a working tree (`.cdc/` is git-ignored). */
class Locations(val root: Path, env: Map<String, String> = System.getenv()) {
    val stateDir: Path = root.resolve(".cdc")
    val warehouse: Path = env["CDC_WAREHOUSE"]?.let { Path.of(it) } ?: stateDir.resolve("warehouse.duckdb")
    val production: Path = Path.of(env["CDC_PRODUCTION_WAREHOUSE"] ?: "/srv/cdc-production/warehouse.duckdb")
    val pidFile: Path = stateDir.resolve("bridge.pid")
    val adminSocket: Path = stateDir.resolve("admin.sock")
    val bridgeLog: Path = stateDir.resolve("bridge.log")
    val exportsDir: Path = stateDir.resolve("exports")
    val baseline: Path = root.resolve("warehouse/schema/baseline.sql")
    val migrations: Path = root.resolve("warehouse/migrations")
    val ops: Path = root.resolve("warehouse/ops")

    fun rehearsalDir(name: String): Path = stateDir.resolve("rehearse").resolve(name)
    fun rehearsalWarehouse(name: String): Path = rehearsalDir(name).resolve("warehouse.duckdb")
}
