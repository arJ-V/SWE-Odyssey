/// <reference types="node" />
// The board's layout, keyboard cursor and filters (views/board/columns.ts, filters.ts): which column
// a card is in, where the cursor goes, and which cards a filter shows. Filters hide cards, never
// move them.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import type { Task } from "@workdock/shared";
import { COLUMNS, columnOf, layout, positionOf, readingOrder, step } from "./columns";
import { NO_FILTER, assigneeFrom, assigneeValue, isActive, matcher, type BoardFilter } from "./filters";

function task(id: string, state: Task["state"], extra: Partial<Task> = {}): Task {
  return { type: "task", id, projectId: "p", title: `Task ${id}`, state, assigneeId: null, labels: [], ...extra };
}

const all = () => true;
const tasks = [task("a", "open"), task("b", "done"), task("c", "open"), task("d", "open"), task("e", "done")];

describe("columns", () => {
  test("open, then done; cards keep the order the API lists them in", () => {
    assert.deepEqual(COLUMNS.map((c) => c.state), ["open", "done"]);
    const [open, done] = layout(tasks, all);
    assert.deepEqual(open.shown.map((t) => t.id), ["a", "c", "d"]);
    assert.deepEqual(done.shown.map((t) => t.id), ["b", "e"]);
    assert.equal(columnOf("done"), 1);
  });

  test("rows the cache is still filling are skipped", () => {
    const [open] = layout([null, task("a", "open"), undefined], all);
    assert.deepEqual(open.all.map((t) => t.id), ["a"]);
  });

  test("filters hide cards and keep them counted", () => {
    const [open] = layout(tasks, (t) => t.id !== "c");
    assert.deepEqual(open.shown.map((t) => t.id), ["a", "d"]);
    assert.equal(open.all.length, 3);
  });

  test("reading order runs down each column in turn", () => {
    assert.deepEqual(readingOrder(layout(tasks, all)), ["a", "c", "d", "b", "e"]);
  });
});

describe("the keyboard cursor", () => {
  const columns = layout(tasks, all);

  test("with nothing selected, any move lands on the first card", () => {
    assert.equal(step(columns, null, "down"), "a");
    assert.equal(step(layout([], all), null, "down"), null);
  });

  test("up and down within a column, stopping at its ends", () => {
    assert.equal(step(columns, "a", "down"), "c");
    assert.equal(step(columns, "d", "down"), null);
    assert.equal(step(columns, "a", "up"), null);
  });

  test("left and right keep the height, or take the last card", () => {
    assert.equal(step(columns, "c", "right"), "e");
    assert.equal(step(columns, "d", "right"), "e");
    assert.equal(step(columns, "e", "left"), "c");
    assert.equal(step(columns, "b", "right"), null);
  });

  test("an empty column is passed over", () => {
    const onlyDone = layout([task("x", "done")], all);
    assert.equal(step(onlyDone, null, "right"), "x");
    assert.equal(step(onlyDone, "x", "left"), null);
    assert.deepEqual(positionOf(onlyDone, "x"), { column: 1, index: 0 });
    assert.equal(positionOf(onlyDone, "nope"), null);
  });
});

describe("filters", () => {
  const me = "u-me";
  const pool = [
    task("1", "open", { assigneeId: me, title: "Write the brief" }),
    task("2", "open", { assigneeId: "u-other", title: "Review the brief", labels: [{ type: "label", id: "l-bug", name: "bug", color: "#000000" }] }),
    task("3", "open", { title: "Unassigned BRIEF notes" }),
  ];
  const ids = (filter: BoardFilter) => pool.filter(matcher(filter, me)).map((t) => t.id);

  test("no filter shows everything and is not active", () => {
    assert.deepEqual(ids(NO_FILTER), ["1", "2", "3"]);
    assert.equal(isActive(NO_FILTER), false);
    assert.equal(isActive({ ...NO_FILTER, text: "   " }), false);
  });

  test("by assignee: me, nobody, someone", () => {
    assert.deepEqual(ids({ ...NO_FILTER, assignee: { kind: "me" } }), ["1"]);
    assert.deepEqual(ids({ ...NO_FILTER, assignee: { kind: "nobody" } }), ["3"]);
    assert.deepEqual(ids({ ...NO_FILTER, assignee: { kind: "person", userId: "u-other" } }), ["2"]);
  });

  test("by label, and by every word of the title in any case", () => {
    assert.deepEqual(ids({ ...NO_FILTER, labelId: "l-bug" }), ["2"]);
    assert.deepEqual(ids({ ...NO_FILTER, text: "brief WRITE" }), ["1"]);
    assert.deepEqual(ids({ ...NO_FILTER, text: "brief" }), ["1", "2", "3"]);
    assert.equal(isActive({ ...NO_FILTER, text: "brief" }), true);
  });

  test("the assignee select's values read back", () => {
    for (const filter of [{ kind: "anyone" }, { kind: "me" }, { kind: "nobody" }, { kind: "person", userId: "u-9" }] as const) {
      assert.deepEqual(assigneeFrom(assigneeValue(filter)), filter);
    }
    assert.deepEqual(assigneeFrom("garbage"), { kind: "anyone" });
  });
});
