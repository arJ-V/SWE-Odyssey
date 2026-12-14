// The templates extension's text forms: the one-task-per-line editor and the key offered for a new
// project. The Templates page and `templates.import` read the same lines, so a template saved in one
// reads back the same in the other.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { MAX_TEMPLATE_TASKS, formatTemplateLines, isProjectKey, parseTemplateLines, suggestProjectKey } from "./templateText.js";

describe("parseTemplateLines", () => {
  test("a line is a title; #labels and @me come out of it", () => {
    const { tasks, problems } = parseTemplateLines("Write the launch post #marketing #Copy\nBook the venue @me\n");
    assert.deepEqual(problems, []);
    assert.deepEqual(tasks, [
      { title: "Write the launch post", labels: ["marketing", "copy"], assignToRunner: false },
      { title: "Book the venue", labels: [], assignToRunner: true },
    ]);
  });

  test("blank lines and // comments are skipped; Windows line endings are lines", () => {
    const { tasks } = parseTemplateLines("// setup\r\n\r\n  First  \r\nSecond");
    assert.deepEqual(tasks.map((t) => t.title), ["First", "Second"]);
  });

  test("a label is a whole word starting with #: issue numbers and C# stay in the title", () => {
    const { tasks } = parseTemplateLines("Port the C# client, see issue#12 #backend");
    assert.deepEqual(tasks[0], { title: "Port the C# client, see issue#12", labels: ["backend"], assignToRunner: false });
  });

  test("the same label twice is one label; @ME in any case assigns", () => {
    const { tasks } = parseTemplateLines("Review #ops #OPS @ME");
    assert.deepEqual(tasks[0], { title: "Review", labels: ["ops"], assignToRunner: true });
  });

  test("an email is not @me", () => {
    const { tasks } = parseTemplateLines("Write to me@example.test");
    assert.equal(tasks[0].assignToRunner, false);
    assert.equal(tasks[0].title, "Write to me@example.test");
  });

  test("problems name their line", () => {
    const long = "x".repeat(201);
    const labels = Array.from({ length: 11 }, (_, i) => `#l${i}`).join(" ");
    const { tasks, problems } = parseTemplateLines(`#only #labels\n${long}\nok\nToo many ${labels}`);
    assert.deepEqual(tasks.map((t) => t.title), ["ok"]);
    assert.deepEqual(problems, [
      { line: 1, message: "has labels but no title" },
      { line: 2, message: "title is longer than 200 characters" },
      { line: 4, message: "has more than 10 labels" },
    ]);
  });

  test("more tasks than a template holds is one problem, line 0", () => {
    const text = Array.from({ length: MAX_TEMPLATE_TASKS + 1 }, (_, i) => `Task ${i}`).join("\n");
    const { problems } = parseTemplateLines(text);
    assert.deepEqual(problems, [{ line: 0, message: `a template has at most ${MAX_TEMPLATE_TASKS} tasks` }]);
  });
});

describe("formatTemplateLines", () => {
  test("reads back unchanged", () => {
    const tasks = [
      { title: "Plan the week", labels: ["planning"], assignToRunner: true },
      { title: "Send the notes", labels: [], assignToRunner: false },
      { title: "Tidy the board", labels: ["ops", "later"], assignToRunner: false },
    ];
    const text = formatTemplateLines(tasks);
    assert.equal(text, "Plan the week #planning @me\nSend the notes\nTidy the board #ops #later");
    assert.deepEqual(parseTemplateLines(text), { tasks, problems: [] });
  });
});

describe("project keys", () => {
  test("a key is a capital letter and 1 to 9 capitals or digits", () => {
    for (const ok of ["WEB", "Q4", "ABCDEFGHIJ", "A1B2"]) assert.equal(isProjectKey(ok), true, ok);
    for (const bad of ["W", "web", "4Q", "ABCDEFGHIJK", "WE B", ""]) assert.equal(isProjectKey(bad), false, bad);
  });

  test("the preferred key when it is free", () => {
    assert.equal(suggestProjectKey("Website relaunch", [], "WEB"), "WEB");
  });

  test("otherwise the initials of the name", () => {
    assert.equal(suggestProjectKey("Website relaunch", ["WEB"], "WEB"), "WR");
    assert.equal(suggestProjectKey("Quarterly planning and review", []), "QPAR");
  });

  test("a one-word name gives its first letters", () => {
    assert.equal(suggestProjectKey("Onboarding", []), "ONBOARDI");
  });

  test("a taken key gets a number, case does not matter for taken keys", () => {
    assert.equal(suggestProjectKey("Website relaunch", ["wr"]), "WR2");
    assert.equal(suggestProjectKey("Website relaunch", ["WR", "WR2", "WR3"]), "WR4");
  });

  test("punctuation separates words", () => {
    assert.equal(suggestProjectKey("R&D/ops", []), "RDO");
  });

  test("a name with no letters still gets a key", () => {
    assert.ok(isProjectKey(suggestProjectKey("2026", [])));
    assert.ok(isProjectKey(suggestProjectKey("!!!", [])));
  });

  test("every suggestion is a valid key", () => {
    for (const name of ["a", "Go", "x y", "Release 2.0 notes", "ÆØÅ", "123 abc", "Équipe d'été"]) {
      assert.ok(isProjectKey(suggestProjectKey(name, ["PR"])), name);
    }
  });
});
