package com.fernbrook.cdc.cli

import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.subcommands

/**
 * Commands registered on top of [rootCommand]'s list. `rootCommand()` names the commands every
 * release has had; commands added since are listed here, so that adding one does not touch that
 * list. The command line is parsed by `Commands.register(rootCommand())`.
 *
 * - [additions]: new commands at the root (`metrics`, `policy`, `meta`).
 * - [replacements]: commands that take the place of a root command of the same name with a
 *   superset of it (`status` with `--json`, `lag` with `--history`). Without the new options a
 *   replacement prints exactly what the command it replaces printed.
 */
object Commands {
    fun additions(): List<CliktCommand> = listOf(MetricsCommand(), PolicyCommand(), MetaCommand())

    fun replacements(): List<CliktCommand> = listOf(StatusReportCommand(), LagReportCommand())

    /**
     * A root with [root]'s commands, in its order, each replaced by the replacement of the same
     * name if there is one, then the [additions] it does not already have.
     */
    fun register(root: CliktCommand): CliktCommand {
        require(root is Cdcctl) { "register takes the cdcctl root command" }
        val existing = root.registeredSubcommands()
        val replacing = replacements().associateBy { it.commandName }
        val names = existing.map { it.commandName }.toSet()
        val merged = existing.map { replacing[it.commandName] ?: it } + additions().filter { it.commandName !in names }
        val duplicates = merged.groupBy { it.commandName }.filterValues { it.size > 1 }.keys
        require(duplicates.isEmpty()) { "two commands named ${duplicates.joinToString(", ")}" }
        return Cdcctl().subcommands(merged)
    }
}
