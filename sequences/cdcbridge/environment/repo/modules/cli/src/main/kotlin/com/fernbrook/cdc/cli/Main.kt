package com.fernbrook.cdc.cli

import com.fernbrook.cdc.app.BridgeContext
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.CliktError
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.ProgramResult
import com.github.ajalt.clikt.core.parse
import com.github.ajalt.clikt.core.subcommands
import com.github.ajalt.clikt.parameters.options.option
import kotlin.system.exitProcess

/** Options of the root command, set before any subcommand runs. */
object Globals {
    var root: String? = null
    var rehearsal: String? = null

    fun context(): BridgeContext = BridgeContext(BridgeContext.findRoot(root), rehearsal ?: System.getenv("CDC_REHEARSAL"))
}

class Cdcctl : CliktCommand(name = "cdcctl") {
    private val root by option("--root", help = "repository root (default: found upwards from the working directory)")
    private val rehearsal by option("--rehearsal", help = "work on rehearsal NAME (its clone, slot and warehouse copy)")

    override fun help(context: Context) = "Operate the cdcbridge change data capture bridge and its warehouse."

    override fun run() {
        Globals.root = root
        Globals.rehearsal = rehearsal
    }
}

/** Fails the command with a message and exit code 1. */
class CommandFailed(message: String) : CliktError(message, statusCode = 1)

fun rootCommand(): CliktCommand = Cdcctl().subcommands(
    DeployCommand(), VerifyCommand(), RunCommand(), StopCommand(), StatusCommand(), LagCommand(),
    SyncOnceCommand(), SimulateFailoverCommand(), BootstrapCommand(), ResyncCommand(), VerifyParityCommand(),
    SourceCommand(), WhCommand("wh"), WhCommand("warehouse"), OpsCommand(), RehearseCommand(),
    MartsCommand(), ExportCommand(), DqCommand(), DumpCommand(),
)

/**
 * Runs one cdcctl command line and returns its exit code, without exiting the JVM. `main` and
 * anything that drives cdcctl in-process (tests) go through here.
 */
object Cli {
    @JvmStatic
    fun run(args: Array<String>): Int {
        val command = Commands.register(rootCommand())
        return try {
            command.parse(args)
            0
        } catch (e: ProgramResult) {
            e.statusCode
        } catch (e: CliktError) {
            val text = command.getFormattedHelp(e)
            if (text != null) {
                if (e.printError) System.err.println(text) else println(text)
            }
            e.statusCode
        } catch (e: Exception) {
            System.err.println("cdcctl: ${e.message ?: e}")
            if (System.getenv("CDC_DEBUG") != null) e.printStackTrace()
            1
        }
    }
}

fun main(args: Array<String>) {
    System.out.flush()
    exitProcess(Cli.run(args))
}
