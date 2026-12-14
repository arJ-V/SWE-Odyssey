package com.fernbrook.cdc.app

import com.fernbrook.cdc.warehouse.AdminSocketServer
import com.fernbrook.cdc.warehouse.Tsv
import org.slf4j.LoggerFactory
import java.nio.file.Files
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.system.exitProcess

/**
 * The bridge: one long-running process per slot (`cdcctl run`). Streams until SIGTERM; owns the
 * warehouse and answers reads on its admin socket meanwhile.
 */
object Bridge {
    private val log = LoggerFactory.getLogger(Bridge::class.java)

    fun run(context: BridgeContext): Int {
        val stop = AtomicBoolean(false)
        val done = java.util.concurrent.CountDownLatch(1)
        Runtime.getRuntime().addShutdownHook(Thread {
            stop.set(true)
            done.await(20, java.util.concurrent.TimeUnit.SECONDS)
        })
        Files.createDirectories(context.locations.stateDir)
        Files.writeString(context.locations.pidFile, ProcessHandle.current().pid().toString())
        try {
            context.openWarehouse().use { warehouse ->
                AdminSocketServer(context.locations.adminSocket) { sql ->
                    synchronized(warehouse) { Tsv.of(warehouse, sql) }
                }.use { socket ->
                    socket.start()
                    BridgeObservers.start(context, warehouse).use { observers ->
                        log.info("streaming slot {} into {}", context.config.slot, context.warehousePath)
                        println("cdcbridge: streaming slot ${context.config.slot}")
                        val result = try {
                            context.runner(warehouse) { println("cdcbridge: $it") }.runContinuously { stop.get() }
                        } catch (e: Exception) {
                            observers.failed(e)
                            throw e
                        }
                        println("cdcbridge: stopped at ${result.position} after ${result.transactions} transaction(s)")
                        observers.stopped(result)
                    }
                }
            }
            return 0
        } catch (e: Exception) {
            System.err.println("cdcbridge: ${e.message}")
            log.error("bridge failed", e)
            return 1
        } finally {
            Files.deleteIfExists(context.locations.pidFile)
            done.countDown()
        }
    }
}

fun main(args: Array<String>) {
    val root = args.indexOf("--root").takeIf { it >= 0 }?.let { args[it + 1] }
    val rehearsal = args.indexOf("--rehearsal").takeIf { it >= 0 }?.let { args[it + 1] }
    exitProcess(Bridge.run(BridgeContext(BridgeContext.findRoot(root), rehearsal)))
}
