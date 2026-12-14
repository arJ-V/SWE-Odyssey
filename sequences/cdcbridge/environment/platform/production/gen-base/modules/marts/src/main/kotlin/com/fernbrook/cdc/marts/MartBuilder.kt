package com.fernbrook.cdc.marts

import com.fernbrook.cdc.warehouse.SqlScript
import com.fernbrook.cdc.warehouse.Warehouse

data class Mart(val name: String, val sql: String)

/**
 * The SQL marts (runbook `add-a-mart.md`): one view per file under `resources/marts/`, created in
 * the order `marts/index.txt` lists them, in schema `marts`. Finance, support, legal and the
 * catalogue team read them; the exports are built on them.
 */
object MartBuilder {
    fun marts(): List<Mart> {
        val index = resource("marts/index.txt")
            ?: error("marts/index.txt missing from the build")
        return index.lines().map { it.substringBefore('#').trim() }.filter { it.isNotEmpty() }.map { name ->
            Mart(name, resource("marts/$name.sql") ?: error("marts/$name.sql listed in index.txt but missing"))
        }
    }

    fun build(warehouse: Warehouse, log: (String) -> Unit = {}): Int {
        val marts = marts()
        warehouse.transaction {
            warehouse.execute("CREATE SCHEMA IF NOT EXISTS marts")
            for (m in marts) {
                for (statement in SqlScript.split(m.sql)) {
                    try {
                        warehouse.connection.createStatement().use { it.execute(statement) }
                    } catch (e: Exception) {
                        throw IllegalStateException("marts/${m.name}.sql: ${e.message?.lineSequence()?.first()}", e)
                    }
                }
            }
        }
        log("marts: built ${marts.size} view(s)")
        return marts.size
    }

    private fun resource(path: String): String? =
        MartBuilder::class.java.classLoader.getResourceAsStream(path)?.use { it.readBytes().toString(Charsets.UTF_8) }
}
