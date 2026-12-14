// What the search index keeps of each entity, and which kinds a request may find
// (docs/adr/0013-search.md). Only text and ids are indexed; whether a hit may be shown is read when
// someone searches.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { SEARCH_KINDS } from "@workdock/shared";
import { documentOf } from "./documents.js";
import { findableKinds } from "./service.js";

const P = "00000000-0000-4000-8000-0000000000a1";
const T = "00000000-0000-4000-8000-0000000000b1";
const C = "00000000-0000-4000-8000-0000000000c1";
const U = "00000000-0000-4000-8000-0000000000d1";

describe("documentOf", () => {
  test("a project: its name, found by its key too", () => {
    const doc = documentOf({ type: "project", id: P, key: "WEB", name: "Website", status: "archived", openTaskCount: 2,
      archivedAt: null, archivedBy: null });
    assert.deepEqual(doc, { entity: "project", entityId: P, extension: null, projectId: P, taskId: null, title: "Website", body: "WEB" });
  });

  test("a task: its title, and its labels (sorted) so a label finds its tasks", () => {
    const doc = documentOf({ type: "task", id: T, projectId: P, title: "Fix the footer", state: "open", assigneeId: null,
      labels: [{ type: "label", id: "l2", name: "design", color: "#000000" }, { type: "label", id: "l1", name: "bug", color: "#000000" }] });
    assert.equal(doc?.title, "Fix the footer");
    assert.equal(doc?.body, "bug design");
    assert.equal(doc?.projectId, P);
    assert.equal(doc?.taskId, T);
    assert.equal(doc?.extension, null);
  });

  test("a comment belongs to the comments extension; a deleted one has no document", () => {
    const comment = { type: "comment" as const, id: C, taskId: T, projectId: P, authorId: U, authorName: "Dev Member",
      body: "Looks good to me", mentions: [], reactions: [], createdAt: "2026-01-01T00:00:00.000Z", editedAt: null,
      deletedAt: null, deletedBy: null };
    assert.deepEqual(documentOf(comment), { entity: "comment", entityId: C, extension: "comments", projectId: P, taskId: T,
      title: "", body: "Looks good to me" });
    assert.equal(documentOf({ ...comment, body: "", deletedAt: "2026-01-02T00:00:00.000Z", deletedBy: U }), null);
  });

  test("a template: its name, description and task titles, in no project", () => {
    const doc = documentOf({ type: "project_template", id: P, name: "Launch", description: "For launches", suggestedKey: null,
      tasks: [{ title: "Write the post", labels: [], assignToRunner: false }, { title: "Book the room", labels: ["ops"], assignToRunner: true }],
      createdBy: U, creatorName: "Dev Admin", createdAt: "2026-01-01T00:00:00.000Z", updatedAt: "2026-01-01T00:00:00.000Z",
      useCount: 0, lastUsedAt: null });
    assert.equal(doc?.entity, "project_template");
    assert.equal(doc?.extension, "templates");
    assert.equal(doc?.projectId, null);
    assert.equal(doc?.body, "For launches Write the post Book the room");
  });
});

describe("findableKinds", () => {
  test("everything while every extension is on", () => {
    const { findable, hidden } = findableKinds(["comments", "templates", "labels"]);
    assert.deepEqual(findable, [...SEARCH_KINDS]);
    assert.deepEqual(hidden, []);
  });

  test("an extension's kinds are hidden while it is off; core's never are", () => {
    assert.deepEqual(findableKinds(["templates"]), { findable: ["project", "task", "project_template"], hidden: ["comment"] });
    assert.deepEqual(findableKinds([]), { findable: ["project", "task"], hidden: ["comment", "project_template"] });
  });
});
