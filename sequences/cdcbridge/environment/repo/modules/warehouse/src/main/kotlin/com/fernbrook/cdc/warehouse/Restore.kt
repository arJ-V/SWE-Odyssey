package com.fernbrook.cdc.warehouse

import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardCopyOption

/**
 * Attaching the production warehouse (runbook `on-call.md`): a copy of the read-only production
 * file, which must belong to the same production as the source it will follow. The warehouse's
 * `meta.production.system_identifier` names the cluster its LSNs come from.
 */
object Restore {
    fun attach(production: Path, target: Path, sourceSystemId: String, replace: Boolean, log: (String) -> Unit): Boolean {
        if (Files.exists(target) && !replace) return false
        require(Files.isRegularFile(production)) { "no production warehouse at $production" }
        val id = Warehouse.open(production, readOnly = true).use { Meta(it).productionId() }
        if (id != sourceSystemId) {
            throw LedgerException(
                "the production warehouse at $production belongs to production $id, but the source is $sourceSystemId: refusing to attach it"
            )
        }
        Files.createDirectories(target.toAbsolutePath().parent)
        val tmp = target.resolveSibling(target.fileName.toString() + ".attaching")
        Files.copy(production, tmp, StandardCopyOption.REPLACE_EXISTING)
        tmp.toFile().setWritable(true, true)
        Files.deleteIfExists(target.resolveSibling(target.fileName.toString() + ".wal"))
        Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
        log("warehouse: attached production $id from $production")
        return true
    }
}
