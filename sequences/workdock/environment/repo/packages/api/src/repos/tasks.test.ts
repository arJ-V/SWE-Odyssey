// owns: (none: the test reads and writes through the repositories it tests; fixtures come from ../db/scratch.ts)
// Tasks and labels on a scratch database (docs/runbooks/testing.md): the task entity with its labels,
// partial updates, "My tasks", and labels in one workspace only.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { ROLES } from "@workdock/shared";
import { scratchDatabase, type Person, type Scratch } from "../db/scratch.js";
import * as labels from "./labels.js";
import * as tasks from "./tasks.js";

const [OWNER, , MEMBER] = ROLES;

let s: Scratch;
let ws: { id: string };
let other: { id: string };
let project: { id: string };
let attic: { id: string };
let people: Person[];

before(async () => {
  s = await scratchDatabase("tasks");
  people = await s.people(3);
  ws = await s.workspace("test-tasks");
  other = await s.workspace("test-tasks-other");
  await s.member(ws.id, people[0], OWNER);
  await s.member(ws.id, people[1], MEMBER);
  await s.member(other.id, people[2], OWNER);
  project = await s.project(ws.id, "WEB", "Website");
  attic = await s.project(ws.id, "OLD", "Attic", "archived");
});

after(async () => {
  await s?.close();
});

describe("tasks", () => {
  test("create: an open task without labels, assigned when asked", async () => {
    const made = await tasks.create(s.ctx(ws.id, people[0].id), project.id, { title: "Write the brief", assigneeId: people[1].id });
    assert.deepEqual(made, {
      type: "task", id: made.id, projectId: project.id, title: "Write the brief", state: "open", assigneeId: people[1].id, labels: [],
    });
    assert.deepEqual(await tasks.get(s.ctx(ws.id), made.id), made);
  });

  test("tasks made in one transaction are listed in the order they were made", async () => {
    const titles = ["one", "two", "three", "four", "five"];
    const fresh = await s.project(ws.id, "ORDER", "Order");
    await s.transaction(ws.id, people[0].id, async (ctx) => {
      for (const title of titles) await tasks.create(ctx, fresh.id, { title });
    });
    assert.deepEqual((await tasks.list(s.ctx(ws.id), fresh.id)).map((t) => t.title), titles);
  });

  test("a patch changes only what it names", async () => {
    const made = await tasks.create(s.ctx(ws.id), project.id, { title: "Sketch", assigneeId: people[0].id });
    const renamed = await tasks.update(s.ctx(ws.id), made.id, { title: "Sketch the layout" });
    assert.deepEqual(renamed, { ...made, title: "Sketch the layout" });
    const done = await tasks.update(s.ctx(ws.id), made.id, { state: "done" });
    assert.deepEqual(done, { ...renamed, state: "done" });
    const unassigned = await tasks.update(s.ctx(ws.id), made.id, { assigneeId: null });
    assert.equal(unassigned?.assigneeId, null);
    assert.equal(unassigned?.state, "done");
    const reopened = await tasks.update(s.ctx(ws.id), made.id, { state: "open" });
    assert.equal(reopened?.state, "open");
  });

  test("doneSince: tasks finished since a time, oldest first", async () => {
    const start = new Date(Date.now() - 1000).toISOString();
    const a = await tasks.create(s.ctx(ws.id), project.id, { title: "Finish A" });
    const b = await tasks.create(s.ctx(ws.id), project.id, { title: "Finish B" });
    await tasks.update(s.ctx(ws.id), b.id, { state: "done" });
    await tasks.update(s.ctx(ws.id), a.id, { state: "done" });
    const ids = (await tasks.doneSince(s.ctx(ws.id), start)).map((t) => t.id);
    assert.ok(ids.indexOf(b.id) >= 0 && ids.indexOf(b.id) < ids.indexOf(a.id));
    assert.deepEqual(await tasks.doneSince(s.ctx(ws.id), new Date(Date.now() + 60_000).toISOString()), []);
  });

  test("assignedTo leaves out archived projects", async () => {
    const mine = await tasks.create(s.ctx(ws.id), project.id, { title: "Mine", assigneeId: people[1].id });
    const shelved = await s.task(ws.id, attic.id, "Shelved", { assigneeId: people[1].id });
    const ids = (await tasks.assignedTo(s.ctx(ws.id), people[1].id)).map((t) => t.id);
    assert.ok(ids.includes(mine.id));
    assert.ok(!ids.includes(shelved.id));
  });

  test("listAll covers every project, archived ones too", async () => {
    const ids = new Set((await tasks.listAll(s.ctx(ws.id))).map((t) => t.projectId));
    assert.ok(ids.has(project.id) && ids.has(attic.id));
  });

  test("another workspace's task can be neither read nor changed", async () => {
    const theirsProject = await s.project(other.id, "THEIRS");
    const theirs = await s.task(other.id, theirsProject.id, "Theirs");
    assert.equal(await tasks.get(s.ctx(ws.id), theirs.id), null);
    assert.equal(await tasks.update(s.ctx(ws.id), theirs.id, { title: "Taken" }), null);
    assert.equal((await tasks.get(s.ctx(other.id), theirs.id))?.title, "Theirs");
  });
});

describe("labels", () => {
  test("a label without a colour gets the house colours in turn", async () => {
    const first = await labels.create(s.ctx(ws.id), "bug");
    const second = await labels.create(s.ctx(ws.id), "design");
    for (const label of [first, second]) assert.match(label.color, /^#[0-9a-f]{6}$/i);
    assert.notEqual(first.color, second.color);
    const chosen = await labels.create(s.ctx(ws.id), "later", "#123456");
    assert.equal(chosen.color, "#123456");
    assert.deepEqual((await labels.list(s.ctx(ws.id))).map((l) => l.name).sort(), ["bug", "design", "later"]);
  });

  test("attach shows the label on the task, once; detach takes it off", async () => {
    const task = await tasks.create(s.ctx(ws.id), project.id, { title: "Label me" });
    const bug = (await labels.list(s.ctx(ws.id))).find((l) => l.name === "bug")!;
    await labels.attach(s.ctx(ws.id), task.id, bug.id);
    await labels.attach(s.ctx(ws.id), task.id, bug.id);
    const labelled = (await tasks.get(s.ctx(ws.id), task.id))!;
    assert.deepEqual(labelled.labels.map((l) => [l.type, l.name]), [["label", "bug"]]);
    await labels.detach(s.ctx(ws.id), task.id, bug.id);
    assert.deepEqual((await tasks.get(s.ctx(ws.id), task.id))!.labels, []);
  });

  test("another workspace's label cannot be attached", async () => {
    const task = await tasks.create(s.ctx(ws.id), project.id, { title: "Not theirs" });
    const foreign = await labels.create(s.ctx(other.id), "foreign");
    await labels.attach(s.ctx(ws.id), task.id, foreign.id);
    assert.deepEqual((await tasks.get(s.ctx(ws.id), task.id))!.labels, []);
    assert.equal(await labels.get(s.ctx(ws.id), foreign.id), null);
    assert.equal(await labels.remove(s.ctx(ws.id), foreign.id), false);
  });

  test("purge removes the workspace's labels from every task, and no one else's", async () => {
    const task = await tasks.create(s.ctx(ws.id), project.id, { title: "Purge me" });
    const design = (await labels.list(s.ctx(ws.id))).find((l) => l.name === "design")!;
    await labels.attach(s.ctx(ws.id), task.id, design.id);
    const count = await labels.purge(s.ctx(ws.id));
    assert.equal(count, 3);
    assert.deepEqual(await labels.list(s.ctx(ws.id)), []);
    assert.deepEqual((await tasks.get(s.ctx(ws.id), task.id))!.labels, []);
    assert.deepEqual((await labels.list(s.ctx(other.id))).map((l) => l.name), ["foreign"]);
  });
});
