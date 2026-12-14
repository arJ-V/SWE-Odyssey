package com.fernbrook.cdc.bootstrap

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class KeyRangeTest {
    private val columns = listOf(
        Triple("order_id", "bigint", true),
        Triple("note", "text", false),
        Triple("line_no", "integer", true),
        Triple("placed_at", "timestamp with time zone", true),
    )

    @Test
    fun `a composite key compares as a row, in key order`() {
        val k = KeyRange.of("app.lines", listOf("order_id", "line_no"), columns)
        k.orderBy shouldBe "\"app\".\"lines\".\"order_id\", \"app\".\"lines\".\"line_no\""
        k.afterPredicate shouldBe "(\"app\".\"lines\".\"order_id\", \"app\".\"lines\".\"line_no\") > (CAST(? AS bigint), CAST(? AS integer))"
        k.keyOf(listOf("41", "x", "3", "2025-01-02 03:04:05+00")) shouldBe listOf("41", "3")
    }

    @Test
    fun `types keep their modifiers and quoting`() {
        val k = KeyRange.of("app.items", listOf("Code"), listOf(Triple("Code", "character varying(12)", true)))
        k.afterPredicate shouldBe "(\"app\".\"items\".\"Code\") > (CAST(? AS character varying(12)))"
    }

    @Test
    fun `a nullable or missing key column is refused`() {
        shouldThrow<IllegalArgumentException> { KeyRange.of("app.lines", listOf("note"), columns) }.message shouldContain "nullable"
        shouldThrow<IllegalArgumentException> { KeyRange.of("app.lines", listOf("nope"), columns) }
        shouldThrow<IllegalArgumentException> { KeyRange.of("app.lines", emptyList(), columns) }
    }

    @Test
    fun `a NULL key value read back is an error, not a skipped row`() {
        val k = KeyRange.of("app.lines", listOf("order_id"), columns)
        shouldThrow<IllegalStateException> { k.keyOf(listOf(null, "x", "1", "t")) }
    }
}
