// Search on a scratch database (docs/adr/0013-search.md): documents follow what the activity log
// records, and whether a hit is shown is read from the entity tables when someone searches: an
// archived project leaves the default results (and comes back when it is restored, however that
// is done), a switched-off extension's documents are not found, a deleted comment is gone.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { ROLES, handleOf, type SearchQueryT } from "@workdock/shared";
import { scratchDatabase, type Person, type Scratch } from "../db/scratch.js";
import * as activity from "../repos/activity.js";
import * as comments from "../repos/comments.js";
import * as projects from "../repos/projects.js";
import * as index from "../repos/search.js";
import * as tasks from "../repos/tasks.js";
import { search } from "./service.js";

const [OWNER, , MEMBER] = ROLES;
const ALL_ON = ["comments", "templates", "labels", "macros", "standup", "export-csv"];

let s: Scratch;
let ws: { id: string };
let other: { id: string };
let people: Person[];
let web: { id: string };
let attic: { id: string };

const ctx = () => s.ctx(ws.id, people[0].id);
const find = (q: string, extra: Partial<SearchQueryT> = {}, on = ALL_ON) => search(ctx(), on, { q, ...extra });
const ids = async (q: string, extra: Partial<SearchQueryT> = {}, on = ALL_ON) => (await find(q, extra, on)).hits.map((h) => h.id);

async function recorded<T extends { id: string }>(action: string, entity: string, was: unknown, now: T): Promise<T> {
  await activity.record(ctx(), { actorId: people[0].id, action, entity, entityId: now.id, before: was, after: now });
  return now;
}

before(async () => {
  s = await scratchDatabase("search");
  people = await s.people(2);
  ws = await s.workspace("test-search");
  other = await s.workspace("test-search-other");
  await s.member(ws.id, people[0], OWNER);
  await s.member(ws.id, people[1], MEMBER);
  await s.member(other.id, people[0], OWNER);
  web = await recorded("templates.apply", "project", null, await projects.create(ctx(), "WEB", "Website relaunch"));
  attic = await recorded("templates.apply", "project", null, await projects.create(ctx(), "ATTIC", "Attic notebook"));
});

after(async () => {
  await s?.close();
});

describe("finding what was recorded", () => {
  test("a task made through a recorded change is found by a word and by the start of one", async () => {
    const task = await recorded("tasks.create", "task", null, await tasks.create(ctx(), web.id, { title: "Translate the pricing page" }));
    assert.deepEqual(await ids("pricing "), [`task:${task.id}`]);
    assert.deepEqual(await ids("transl"), [`task:${task.id}`]);
    const [hit] = (await find("pricing")).hits;
    assert.equal(hit.kind, "task");
    assert.equal(hit.projectKey, "WEB");
    assert.equal(hit.taskState, "open");
  });

  test("a rename is found by its new words, not its old ones", async () => {
    const made = await recorded("tasks.create", "task", null, await tasks.create(ctx(), web.id, { title: "Draft the newsletter" }));
    await recorded("tasks.update", "task", made, (await tasks.update(ctx(), made.id, { title: "Send the bulletin" }))!);
    assert.deepEqual(await ids("newsletter "), []);
    assert.deepEqual(await ids("bulletin "), [`task:${made.id}`]);
  });

  test("phrases, exclusions and in:KEY", async () => {
    const a = await recorded("tasks.create", "task", null, await tasks.create(ctx(), web.id, { title: "Review launch checklist" }));
    const b = await recorded("tasks.create", "task", null, await tasks.create(ctx(), web.id, { title: "Checklist for the launch review" }));
    assert.deepEqual(await ids('"launch checklist"'), [`task:${a.id}`]);
    assert.deepEqual(await ids("checklist -review "), []);
    assert.deepEqual(new Set(await ids("checklist in:WEB")), new Set([`task:${a.id}`, `task:${b.id}`]));
    assert.deepEqual(await ids("checklist in:ATTIC"), []);
  });

  test("a project is found by its name and its key", async () => {
    assert.ok((await ids("relaunch ")).includes(`project:${web.id}`));
    assert.ok((await ids("web ")).includes(`project:${web.id}`));
  });

  test("filters alone are refused: they ask for nothing", async () => {
    await assert.rejects(find("in:WEB"), (e: { code?: string }) => e.code === "invalid");
  });

  test("another workspace's documents are never found", async () => {
    const theirs = await s.project(other.id, "THEIRS", "Theirs");
    const made = await s.task(other.id, theirs.id, "Translate everything");
    const task = (await tasks.get(s.ctx(other.id), made.id))!;
    await activity.record(s.ctx(other.id, people[0].id), {
      actorId: people[0].id, action: "tasks.create", entity: "task", entityId: task.id, before: null, after: task,
    });
    const there = await search(s.ctx(other.id, people[0].id), ALL_ON, { q: "everything " });
    assert.deepEqual(there.hits.map((h) => h.id), [`task:${task.id}`]);
    assert.deepEqual(await ids("everything "), []);
  });
});

describe("what may be shown is read when someone searches", () => {
  test("an archived project and its tasks leave the default results and are there with archived", async () => {
    const task = await recorded("tasks.create", "task", null, await tasks.create(ctx(), attic.id, { title: "Catalogue the boxes" }));
    assert.deepEqual(await ids("catalogue "), [`task:${task.id}`]);
    await recorded("core.project.archive", "project", await projects.get(ctx(), attic.id), await projects.archive(ctx(), attic.id));
    assert.deepEqual(await ids("catalogue "), []);
    assert.deepEqual(await ids("catalogue ", { archived: true }), [`task:${task.id}`]);
    assert.deepEqual(await ids("catalogue is:archived"), [`task:${task.id}`]);
  });

  test("a project put back without the app (a data migration) is found again at once", async () => {
    await s.sql("UPDATE projects SET status = 'active', archived_at = NULL, archived_by = NULL WHERE id = $1", [attic.id]);
    assert.equal((await ids("catalogue ")).length, 1);
    assert.ok((await ids("notebook ")).includes(`project:${attic.id}`));
  });

  test("comments are found while the comments extension is on, and not while it is off", async () => {
    const task = await recorded("tasks.create", "task", null, await tasks.create(ctx(), web.id, { title: "Pick a font" }));
    const comment = await comments.add(ctx(), task.id, web.id, "Garamond reads well @x", [{ userId: people[1].id, handle: handleOf(people[1].email) }]);
    await recorded("comments.add", "comment", null, comment);
    assert.deepEqual(await ids("garamond "), [`comment:${comment.id}`]);
    const off = ALL_ON.filter((id) => id !== "comments");
    const result = await find("garamond ", {}, off);
    assert.deepEqual(result.hits, []);
    assert.deepEqual(result.hidden, ["comment"]);
    assert.deepEqual(await ids("garamond "), [`comment:${comment.id}`], "and back when it is on");
    const [hit] = (await find("garamond ")).hits;
    assert.equal(hit.title, "Pick a font", "a comment's hit is titled by its task");
  });

  test("a deleted comment is not found", async () => {
    const [hit] = (await find("garamond ")).hits;
    const was = (await comments.get(ctx(), hit.entityId))!;
    await recorded("comments.delete", "comment", was, (await comments.remove(ctx(), hit.entityId))!);
    assert.deepEqual(await ids("garamond "), []);
  });

  test("kinds narrow the search; a kind of an extension that is off is reported hidden", async () => {
    const result = await find("font", { kinds: "task,comment" }, ["templates"]);
    assert.deepEqual(result.hits.map((h) => h.kind), ["task"]);
    assert.deepEqual(result.hidden, ["comment"]);
    await assert.rejects(find("font", { kinds: "label" }), (e: { code?: string }) => e.code === "invalid");
  });
});

describe("the index itself", () => {
  test("reindex rebuilds documents from the tables after a change made by hand", async () => {
    const task = await recorded("tasks.create", "task", null, await tasks.create(ctx(), web.id, { title: "Old wording" }));
    await s.sql("UPDATE tasks SET title = 'Fresh phrasing' WHERE id = $1", [task.id]);
    assert.deepEqual(await ids("phrasing "), [], "a change by hand is not indexed");
    const count = await index.reindex(ctx());
    assert.ok(count > 0);
    assert.deepEqual(await ids("phrasing "), [`task:${task.id}`]);
  });

  test("counts per kind, and how many may be shown now", async () => {
    const counts = await index.counts(ctx());
    const byKind = new Map(counts.map((c) => [c.entity, c]));
    assert.ok((byKind.get("task")?.documents ?? 0) > 0);
    assert.ok((byKind.get("project")?.shown ?? 0) >= 2);
  });

  test("pages: limit, offset and more", async () => {
    for (const n of [1, 2, 3]) await recorded("tasks.create", "task", null, await tasks.create(ctx(), web.id, { title: `Paging item ${n}` }));
    const first = await find("paging ", { limit: 2 });
    assert.equal(first.hits.length, 2);
    assert.equal(first.more, true);
    const rest = await find("paging ", { limit: 2, offset: 2 });
    assert.equal(rest.hits.length, 1);
    assert.equal(rest.more, false);
  });
});
