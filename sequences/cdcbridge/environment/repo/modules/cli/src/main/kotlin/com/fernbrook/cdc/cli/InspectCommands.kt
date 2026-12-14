package com.fernbrook.cdc.cli

import com.fernbrook.cdc.source.SourceOps
import com.fernbrook.cdc.warehouse.AppliedStep
import com.fernbrook.cdc.warehouse.CatalogDocs
import com.fernbrook.cdc.warehouse.ColumnReport
import com.fernbrook.cdc.warehouse.ColumnReportText
import com.fernbrook.cdc.warehouse.Explainer
import com.fernbrook.cdc.warehouse.FileReader
import com.fernbrook.cdc.warehouse.InventoryText
import com.fernbrook.cdc.warehouse.Ledger
import com.fernbrook.cdc.warehouse.LedgerDiff
import com.fernbrook.cdc.warehouse.LedgerDiffText
import com.fernbrook.cdc.warehouse.LedgerInputs
import com.fernbrook.cdc.warehouse.MetaBrowser
import com.fernbrook.cdc.warehouse.MetaBrowserText
import com.fernbrook.cdc.warehouse.PlanText
import com.fernbrook.cdc.warehouse.ResultText
import com.fernbrook.cdc.warehouse.StorageReport
import com.fernbrook.cdc.warehouse.StorageReportText
import com.fernbrook.cdc.warehouse.TableInventory
import com.fernbrook.cdc.warehouse.Warehouse
import com.fernbrook.cdc.warehouse.WarehouseReader
import com.fernbrook.cdc.warehouse.WarehouseReaders
import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.Context
import com.github.ajalt.clikt.core.ProgramResult
import com.github.ajalt.clikt.core.subcommands
import com.github.ajalt.clikt.parameters.arguments.argument
import com.github.ajalt.clikt.parameters.options.flag
import com.github.ajalt.clikt.parameters.options.multiple
import com.github.ajalt.clikt.parameters.options.option
import com.github.ajalt.clikt.parameters.types.choice
import com.github.ajalt.clikt.parameters.types.int
import com.github.ajalt.clikt.parameters.types.long
import java.nio.file.Files

/*
 * The read-only inspection commands of ADR 0022: `wh tables`, `wh columns`, `wh size`,
 * `wh explain`, `ops diff` and `meta`. Each reads through one WarehouseReader: the running
 * bridge's admin socket when one answers, else the warehouse file opened read-only. None writes.
 */

private const val READ_TIMEOUT_MS = 60_000L

private fun inspectionReader(): WarehouseReader {
    val context = Globals.context()
    return WarehouseReaders.open(context.warehousePath, context.locations.adminSocket, READ_TIMEOUT_MS)
}

private fun layoutOf(vertical: Boolean, tsv: Boolean) = when {
    tsv -> ResultText.Layout.TSV
    vertical -> ResultText.Layout.VERTICAL
    else -> ResultText.Layout.GRID
}

class WhTablesCommand : CliktCommand(name = "tables") {
    private val schemas by option("--schema", help = "only this schema; repeatable").multiple()
    private val like by option("--like", help = "only names matching this LIKE pattern (schema.name or name)")
    private val exact by option("--exact", help = "count rows exactly instead of DuckDB's estimate").flag()
    private val undocumented by option("--undocumented", help = "only tables and views catalog.yaml does not document").flag()
    private val tsv by option("--tsv", help = "tab-separated, for scripts").flag()
    override fun help(context: Context) =
        "Every table and view of the warehouse with its row count, column count, key and catalog owner, and the catalog entries the warehouse lacks."

    override fun run() {
        inspectionReader().use { reader ->
            val inventory = TableInventory(reader, CatalogDocs.load(Globals.context().root))
                .list(TableInventory.Filter(schemas.toSet(), like, undocumented, exact))
            echo(InventoryText.render(inventory, layoutOf(false, tsv)).trimEnd())
        }
    }
}

class WhColumnsCommand : CliktCommand(name = "columns") {
    private val table by argument(help = "schema.table (default schema raw)")
    private val tsv by option("--tsv", help = "tab-separated, for scripts").flag()
    override fun help(context: Context) =
        "A table's columns: type, nullability, default, key, the catalog's meaning and, for raw and hist, the table policy's decision; " +
            "raw lined up against hist."

    override fun run() {
        val context = Globals.context()
        inspectionReader().use { reader ->
            val report = ColumnReport(reader, CatalogDocs.load(context.root)) { t, c ->
                context.policy.tables[t]?.let { if (it.decides(c)) describeDecision(it.decide(c)) else "redact (default)" }
            }.report(table)
            echo(ColumnReportText.render(report, layoutOf(false, tsv)).trimEnd())
        }
    }
}

class WhSizeCommand : CliktCommand(name = "size") {
    private val schemas by option("--schema", help = "only this schema's tables; repeatable").multiple()
    private val top by option("--top", metavar = "N", help = "only the N largest tables").int()
    override fun help(context: Context) =
        "Where the warehouse file's space goes: blocks used and free, the WAL, and each table's blocks and compressions."

    override fun run() {
        val context = Globals.context()
        inspectionReader().use { reader ->
            echo(StorageReportText.render(StorageReport(reader, context.warehousePath).report(schemas.toSet()), top).trimEnd())
        }
    }
}

class WhExplainCommand : CliktCommand(name = "explain") {
    private val sql by argument()
    private val analyze by option("--analyze", help = "run the statement and show actual rows and times (reads only)").flag()
    override fun help(context: Context) = "The plan DuckDB chooses for a query, as a tree with each scan's table, filters and estimate."
    override fun run() {
        inspectionReader().use { reader -> echo(PlanText.render(Explainer(reader).explain(sql, analyze)).trimEnd()) }
    }
}

class OpsDiffCommand : CliktCommand(name = "diff") {
    private val all by option("--all", help = "list applied steps too").flag()
    private val against by option("--against", help = "also compare this tree's warehouse ledgers with production's").choice("production")
    override fun help(context: Context) =
        "Each ledger's steps in the tree against its record, with deploy's rules: applied, pending or refused, and the next free number. " +
            "Exit 1 when deploy would refuse a step."

    override fun run() {
        val context = Globals.context()
        inspectionReader().use { reader ->
            val kinds = mapOf(
                Ledger.SOURCE_OPS to SourceOps.KINDS,
                Ledger.WAREHOUSE_OPS to Warehouse.inMemory().use { opRegistry(context, it).kinds().keys },
            )
            val diff = LedgerDiff(kinds)
            val sourceApplied = SourceOps(context.source, context.root).applied().map { AppliedStep(it.number, it.name, it.kind, it.appliedAt) }
            val reports = listOf(
                diff.compare(Ledger.SOURCE_OPS, LedgerInputs.tree(context.root, Ledger.SOURCE_OPS), sourceApplied),
                diff.compare(Ledger.MIGRATIONS, LedgerInputs.tree(context.root, Ledger.MIGRATIONS), LedgerInputs.migrationsApplied(reader)),
                diff.compare(Ledger.WAREHOUSE_OPS, LedgerInputs.tree(context.root, Ledger.WAREHOUSE_OPS), LedgerInputs.warehouseOpsApplied(reader)),
            )
            for (r in reports) echo(LedgerDiffText.render(r, all).trimEnd())
            if (against == "production") {
                val production = context.locations.production
                if (!Files.exists(production)) throw CommandFailed("no production warehouse at $production")
                FileReader(Warehouse.open(production, readOnly = true), READ_TIMEOUT_MS, closeWarehouse = true).use { prod ->
                    echo(LedgerDiffText.renderBetween(Ledger.MIGRATIONS,
                        diff.between(LedgerInputs.migrationsApplied(reader), LedgerInputs.migrationsApplied(prod)), "this tree", "production").trimEnd())
                    echo(LedgerDiffText.renderBetween(Ledger.WAREHOUSE_OPS,
                        diff.between(LedgerInputs.warehouseOpsApplied(reader), LedgerInputs.warehouseOpsApplied(prod)), "this tree", "production").trimEnd())
                }
            }
            if (reports.any { it.blocking.isNotEmpty() }) throw ProgramResult(1)
        }
    }
}

class MetaCommand : CliktCommand(name = "meta") {
    init {
        subcommands(MetaListCommand(), MetaShowCommand())
    }
    override fun help(context: Context) = "Browse the bridge's bookkeeping schema (meta), read-only, a page at a time."
    override fun run() = Unit
}

class MetaListCommand : CliktCommand(name = "list") {
    override fun help(context: Context) = "The meta tables with their row counts, keys and catalog descriptions."
    override fun run() {
        inspectionReader().use { reader ->
            echo(MetaBrowserText.renderTables(MetaBrowser(reader, CatalogDocs.load(Globals.context().root)).tables(), reader.via).trimEnd())
        }
    }
}

class MetaShowCommand : CliktCommand(name = "show") {
    private val table by argument(help = "a meta table, e.g. applied_batches")
    private val where by option("--where", metavar = "COLUMN=VALUE", help = "only rows whose column's text equals the value; repeatable").multiple()
    private val after by option("--after", metavar = "KEY", help = "the page after this key (the last key of the page before; parts joined by '|')")
    private val offset by option("--offset", help = "skip N rows (tables without a key)").long()
    private val limit by option("--limit", help = "rows per page (default ${MetaBrowser.DEFAULT_LIMIT})").int()
    private val vertical by option("--vertical", help = "one line per cell").flag()
    private val tsv by option("--tsv", help = "tab-separated, for scripts").flag()
    private val raw by option("--raw", help = "LSN columns as stored, not as X/Y").flag()
    override fun help(context: Context) = "One page of a meta table, in key order."
    override fun run() {
        inspectionReader().use { reader ->
            val request = MetaBrowser.Request(
                table, where.map { MetaBrowser.parseFilter(it) }, after?.split('|'), offset ?: 0, limit ?: MetaBrowser.DEFAULT_LIMIT,
            )
            val page = MetaBrowser(reader, CatalogDocs.load(Globals.context().root)).page(request)
            echo(MetaBrowserText.renderPage(page, layoutOf(vertical, tsv), raw, reader.via).trimEnd())
        }
    }
}
