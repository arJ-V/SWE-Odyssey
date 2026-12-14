/// <reference types="node" />
// `when` expressions (ADR 0002): what the palette evaluates against the context keys to decide
// whether a command is offered. Manifests are written against this grammar, so it must not drift.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { evaluate } from "./when";

describe("when", () => {
  test("no expression means always", () => {
    assert.equal(evaluate(undefined, {}), true);
    assert.equal(evaluate("", {}), true);
  });

  test("a bare key is its truthiness; an unknown key is undefined, so false", () => {
    assert.equal(evaluate("project.open", { "project.open": true }), true);
    assert.equal(evaluate("project.open", { "project.open": false }), false);
    assert.equal(evaluate("project.open", {}), false);
    assert.equal(evaluate("tasks.count", { "tasks.count": 0 }), false);
    assert.equal(evaluate("tasks.count", { "tasks.count": 3 }), true);
  });

  test("literals: numbers, both quotes, true and false", () => {
    assert.equal(evaluate("true", {}), true);
    assert.equal(evaluate("false", {}), false);
    assert.equal(evaluate("view == 'board'", { view: "board" }), true);
    assert.equal(evaluate('view == "list"', { view: "board" }), false);
    assert.equal(evaluate("n == 2.5", { n: 2.5 }), true);
  });

  test("comparisons are strict: a number is not its text", () => {
    assert.equal(evaluate("n == 1", { n: "1" }), false);
    assert.equal(evaluate("n != 1", { n: "1" }), true);
    assert.equal(evaluate("n >= 1", { n: 1 }), true);
    assert.equal(evaluate("n > 1", { n: 1 }), false);
    assert.equal(evaluate("n < 10", { n: 9 }), true);
    assert.equal(evaluate("n <= 9", { n: 9 }), true);
  });

  test("! binds tighter than comparisons and && tighter than ||", () => {
    assert.equal(evaluate("!a", { a: false }), true);
    assert.equal(evaluate("!!a", { a: 1 }), true);
    assert.equal(evaluate("a || b && c", { a: true, b: false, c: false }), true);
    assert.equal(evaluate("(a || b) && c", { a: true, b: false, c: false }), false);
    assert.equal(evaluate("a && !b", { a: true, b: true }), false);
  });

  test("keys may contain dots, as the context keys do", () => {
    const values = { "projects.selection.count": 2, "project.status": "active" };
    assert.equal(evaluate("projects.selection.count > 1 && project.status == 'active'", values), true);
  });

  test("whitespace does not matter", () => {
    assert.equal(evaluate("  a&&b  ", { a: 1, b: 1 }), true);
    assert.equal(evaluate("a\n||\tb", { a: 0, b: 1 }), true);
  });

  test("a character the grammar does not know is an error naming the rest", () => {
    assert.throws(() => evaluate("a + b", { a: 1, b: 1 }), /cannot read " \+ b"/);
    assert.throws(() => evaluate("a = b", {}), /cannot read/);
  });
});
