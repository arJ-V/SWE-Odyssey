package com.fernbrook.cdc.cli

import com.github.ajalt.clikt.core.CliktCommand
import com.github.ajalt.clikt.core.CliktError
import com.github.ajalt.clikt.core.PrintHelpMessage
import com.github.ajalt.clikt.core.parse
import com.github.ajalt.clikt.core.subcommands
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContainAll
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.types.shouldBeInstanceOf
import org.junit.jupiter.api.Test

class CommandsTest {
    private fun registered() = Commands.register(rootCommand())

    @Test
    fun `replacements take their command's place, additions come after the root's commands`() {
        val before = rootCommand().registeredSubcommands().map { it.commandName }
        val after = registered().registeredSubcommands()
        after.map { it.commandName }.take(before.size) shouldBe before
        after.first { it.commandName == "status" }.shouldBeInstanceOf<StatusReportCommand>()
        after.first { it.commandName == "lag" }.shouldBeInstanceOf<LagReportCommand>()
        after.map { it.commandName } shouldContainAll listOf("metrics", "policy")
        after.map { it.commandName }.toSet().size shouldBe after.size
    }

    @Test
    fun `an addition the root already has is not added twice`() {
        val root = Cdcctl().subcommands(rootCommand().registeredSubcommands() + MetricsCommand())
        Commands.register(root).registeredSubcommands().count { it.commandName == "metrics" } shouldBe 1
    }

    @Test
    fun `only the cdcctl root can be extended`() {
        val other = object : CliktCommand(name = "other") {
            override fun run() = Unit
        }
        shouldThrow<IllegalArgumentException> { Commands.register(other) }
    }

    private fun help(vararg args: String): String {
        val command = registered()
        val e = shouldThrow<PrintHelpMessage> { command.parse(arrayOf(*args, "--help")) }
        return command.getFormattedHelp(e)!!
    }

    @Test
    fun `the new options are documented in each command's help`() {
        val lag = help("lag")
        listOf("--history", "--by", "--last", "--batches", "--since", "--until", "--from-batch", "--limit", "--slot", "--json", "--pretty")
            .forEach { lag shouldContain it }
        help("status") shouldContain "--json"
        val metrics = help("metrics")
        listOf("--from", "--only", "--table").forEach { metrics shouldContain it }
    }

    @Test
    fun `history options without --history are refused before anything is read`() {
        val e = shouldThrow<CliktError> { registered().parse(arrayOf("lag", "--batches")) }
        e.message shouldContain "go with --history"
        val f = shouldThrow<CliktError> { registered().parse(arrayOf("lag", "--since", "2025-03-04")) }
        f.message shouldContain "go with --history"
    }
}
