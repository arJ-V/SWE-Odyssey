package com.fernbrook.cdc.warehouse

import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class ResultTextTest {
    private val table = ResultTable(
        listOf("id", "status", "amount"),
        listOf(listOf("7", "open", "12.50"), listOf("12", null, "3.00"), listOf("3", "a very long status that will not fit", "-1.25")),
    )

    @Test
    fun `grid aligns numbers right and marks NULL`() {
        ResultText(maxWidth = 12).render(table) shouldBe """
            id  status        amount
            --  ------------  ------
             7  open           12.50
            12  ∅               3.00
             3  a very long~   -1.25

        """.trimIndent()
    }

    @Test
    fun `vertical prints one cell a line`() {
        ResultText(ResultText.Layout.VERTICAL).render(ResultTable(listOf("id", "note"), listOf(listOf("1", "two\nlines"), listOf("2", null)))) shouldBe
            "-[ RECORD 1 ]----\nid   | 1\nnote | two\\nlines\n-[ RECORD 2 ]----\nid   | 2\nnote | ∅\n"
    }

    @Test
    fun `tsv is what wh query prints`() {
        ResultText(ResultText.Layout.TSV).render(table).lines()[2] shouldBe "12\tNULL\t3.00"
    }

    @Test
    fun `cell formats apply per column`() {
        val t = ResultTable(listOf("pos", "n"), listOf(listOf("16", "16")))
        ResultText().render(t) { c, v -> if (c == "pos") "0/$v" else v }.lines()[2] shouldBe "0/16  16"
    }

    @Test
    fun `footers count rows the same way in every locale`() {
        ResultText.footer(ResultTable(listOf("a"), List(1204) { listOf("x") }), "from w") shouldBe "(1,204 rows, from w)"
        ResultText.footer(ResultTable(listOf("a"), listOf(listOf("x")), truncated = true)) shouldBe "(1 row (more not shown))"
        ResultText(ResultText.Layout.VERTICAL).render(ResultTable(listOf("a"), emptyList())) shouldBe "(no rows)\n"
    }
}
