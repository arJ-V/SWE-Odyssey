// owns: (none: the test reads and writes through the repositories it tests; fixtures come from ../db/scratch.ts)
// The comments and templates repositories on a scratch database (docs/runbooks/testing.md,
// docs/adr/0011-comments-and-templates.md): mentions, soft deletes, reactions, counts; templates'
// tasks in order, names unique without case, use counts.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { ROLES, handleOf } from "@workdock/shared";
import { scratchDatabase, type Person, type Scratch } from "../db/scratch.js";
import * as comments from "./comments.js";
import * as templates from "./templates.js";

const [OWNER, , MEMBER] = ROLES;

let s: Scratch;
let ws: { id: string };
let project: { id: string };
let task: { id: string };
let other: { id: string };
let people: Person[];

const mention = (p: Person) => ({ userId: p.id, handle: handleOf(p.email) });

before(async () => {
  s = await scratchDatabase("comments");
  people = await s.people(3);
  ws = await s.workspace("test-comments");
  for (const [i, p] of people.entries()) await s.member(ws.id, p, i === 0 ? OWNER : MEMBER);
  project = await s.project(ws.id, "WEB", "Website");
  task = await s.task(ws.id, project.id, "Fix the footer");
  other = await s.task(ws.id, project.id, "Ship it");
});

after(async () => {
  await s?.close();
});

describe("comments", () => {
  test("add: the author, the text and the people it mentions, in order", async () => {
    const made = await comments.add(s.ctx(ws.id, people[0].id), task.id, project.id, "Hi @b and @a", [mention(people[2]), mention(people[1])]);
    assert.equal(made.type, "comment");
    assert.equal(made.authorId, people[0].id);
    assert.equal(made.authorName, people[0].name);
    assert.equal(made.body, "Hi @b and @a");
    assert.deepEqual(made.mentions.map((m) => m.userId), [people[2].id, people[1].id]);
    assert.equal(made.editedAt, null);
    assert.equal(made.deletedAt, null);
    assert.deepEqual((await comments.list(s.ctx(ws.id), task.id)).map((c) => c.id), [made.id]);
  });

  test("edit replaces the text and the mentions, and says when", async () => {
    const made = await comments.add(s.ctx(ws.id, people[1].id), task.id, project.id, "first", [mention(people[0])]);
    const edited = await comments.edit(s.ctx(ws.id, people[1].id), made.id, "second", [mention(people[2])]);
    assert.equal(edited?.body, "second");
    assert.deepEqual(edited?.mentions.map((m) => m.userId), [people[2].id]);
    assert.ok(edited?.editedAt);
  });

  test("reactions: once per person, taken back, none on a deleted comment", async () => {
    const made = await comments.add(s.ctx(ws.id, people[0].id), other.id, project.id, "React to me", []);
    await comments.react(s.ctx(ws.id, people[1].id), made.id, "heart", true);
    await comments.react(s.ctx(ws.id, people[1].id), made.id, "heart", true);
    const reacted = await comments.react(s.ctx(ws.id, people[2].id), made.id, "heart", true);
    const heart = reacted?.reactions.find((r) => r.reaction === "heart");
    assert.deepEqual(heart?.userIds, [people[1].id, people[2].id], "earliest first, once each");
    const taken = await comments.react(s.ctx(ws.id, people[1].id), made.id, "heart", false);
    assert.deepEqual(taken?.reactions.find((r) => r.reaction === "heart")?.userIds, [people[2].id]);
    await comments.remove(s.ctx(ws.id, people[0].id), made.id);
    assert.equal(await comments.react(s.ctx(ws.id, people[1].id), made.id, "eyes", true), null);
  });

  test("remove keeps the row without its text, mentions or reactions, and who removed it", async () => {
    const made = await comments.add(s.ctx(ws.id, people[1].id), task.id, project.id, "Oops @x", [mention(people[2])]);
    await comments.react(s.ctx(ws.id, people[2].id), made.id, "eyes", true);
    const removed = await comments.remove(s.ctx(ws.id, people[0].id), made.id);
    assert.equal(removed?.body, "");
    assert.deepEqual(removed?.mentions, []);
    assert.deepEqual(removed?.reactions, []);
    assert.equal(removed?.deletedBy, people[0].id);
    assert.ok(removed?.deletedAt);
    assert.equal(await comments.remove(s.ctx(ws.id, people[0].id), made.id), null, "removing twice");
    assert.equal(await comments.edit(s.ctx(ws.id, people[1].id), made.id, "back", []), null, "editing a removed one");
    assert.ok((await comments.list(s.ctx(ws.id), task.id)).some((c) => c.id === made.id), "still listed");
  });

  test("counts: per task, removed ones not counted", async () => {
    const counts = await comments.counts(s.ctx(ws.id), project.id);
    const byTask = new Map(counts.map((c) => [c.id, c.count]));
    const live = (await comments.list(s.ctx(ws.id), task.id)).filter((c) => !c.deletedAt).length;
    assert.equal(byTask.get(task.id), live);
    assert.equal(byTask.get(other.id), undefined, "its only comment was removed");
  });

  test("mentioning: the newest first, removed ones left out", async () => {
    const mine = await comments.mentioning(s.ctx(ws.id), people[2].id);
    assert.ok(mine.length >= 2);
    for (const c of mine) {
      assert.equal(c.deletedAt, null);
      assert.ok(c.mentions.some((m) => m.userId === people[2].id));
    }
    const times = mine.map((c) => Date.parse(c.createdAt));
    assert.deepEqual(times, [...times].sort((a, b) => b - a));
  });

  test("an empty body is refused by the database", async () => {
    await assert.rejects(comments.add(s.ctx(ws.id, people[0].id), task.id, project.id, "   ", []), (e: { code?: string }) => e.code === "23514");
  });
});

describe("templates", () => {
  const tasks = [
    { title: "Kick off", labels: ["planning"], assignToRunner: true },
    { title: "Write the brief", labels: [], assignToRunner: false },
    { title: "Review", labels: ["ops", "later"], assignToRunner: false },
  ];

  test("save keeps the tasks in order with their labels", async () => {
    const made = await templates.save(s.ctx(ws.id, people[0].id), { name: "Launch", description: "For launches", suggestedKey: "LAU", tasks });
    assert.equal(made.type, "project_template");
    assert.equal(made.createdBy, people[0].id);
    assert.equal(made.creatorName, people[0].name);
    assert.equal(made.suggestedKey, "LAU");
    assert.deepEqual(made.tasks, tasks);
    assert.equal(made.useCount, 0);
    assert.equal(made.lastUsedAt, null);
  });

  test("names are unique in a workspace whatever their case", async () => {
    await assert.rejects(
      templates.save(s.ctx(ws.id, people[1].id), { name: "LAUNCH", tasks: [tasks[0]] }),
      (e: { code?: string }) => e.code === "23505",
    );
  });

  test("list by name, without case", async () => {
    await templates.save(s.ctx(ws.id, people[1].id), { name: "budget prep", tasks: [tasks[1]] });
    await templates.save(s.ctx(ws.id, people[1].id), { name: "Zebra", tasks: [tasks[1]] });
    assert.deepEqual((await templates.list(s.ctx(ws.id))).map((t) => t.name), ["budget prep", "Launch", "Zebra"]);
  });

  test("a template's change touches what it names; tasks are replaced as a whole", async () => {
    const launch = (await templates.list(s.ctx(ws.id))).find((t) => t.name === "Launch")!;
    const renamed = await templates.update(s.ctx(ws.id), launch.id, { name: "Launch day" });
    assert.equal(renamed?.description, "For launches");
    assert.deepEqual(renamed?.tasks, tasks);
    const shorter = await templates.update(s.ctx(ws.id), launch.id, { tasks: [tasks[2]], suggestedKey: null });
    assert.deepEqual(shorter?.tasks, [tasks[2]]);
    assert.equal(shorter?.suggestedKey, null);
    assert.equal(shorter?.name, "Launch day");
  });

  test("markUsed counts uses; remove deletes the template and its tasks", async () => {
    const zebra = (await templates.list(s.ctx(ws.id))).find((t) => t.name === "Zebra")!;
    await templates.markUsed(s.ctx(ws.id), zebra.id);
    await templates.markUsed(s.ctx(ws.id), zebra.id);
    const used = (await templates.get(s.ctx(ws.id), zebra.id))!;
    assert.equal(used.useCount, 2);
    assert.ok(used.lastUsedAt);
    assert.equal(await templates.remove(s.ctx(ws.id), zebra.id), true);
    assert.equal(await templates.get(s.ctx(ws.id), zebra.id), null);
    assert.equal(await templates.remove(s.ctx(ws.id), zebra.id), false);
  });
});
