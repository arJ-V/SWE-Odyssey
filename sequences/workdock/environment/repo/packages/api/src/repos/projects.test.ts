// owns: (none: the test reads and writes through the repository it tests; fixtures come from ../db/scratch.ts)
// The projects repository on a scratch database (docs/runbooks/testing.md): the entity it answers,
// archive and restore, and tenancy (ADR 0005: a workspace never sees another's projects).
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { ROLES } from "@workdock/shared";
import { scratchDatabase, type Person, type Scratch } from "../db/scratch.js";
import * as projects from "./projects.js";

const [OWNER, , MEMBER] = ROLES;

let s: Scratch;
let ws: { id: string };
let other: { id: string };
let people: Person[];

before(async () => {
  s = await scratchDatabase("projects");
  people = await s.people(2);
  ws = await s.workspace("test-projects");
  other = await s.workspace("test-projects-other");
  await s.member(ws.id, people[0], OWNER);
  await s.member(ws.id, people[1], MEMBER);
  await s.member(other.id, people[0], OWNER);
});

after(async () => {
  await s?.close();
});

describe("projects", () => {
  test("list: active ones by name, with their open tasks counted", async () => {
    const web = await s.project(ws.id, "WEB", "Website");
    await s.project(ws.id, "APP", "App");
    await s.project(ws.id, "OLD", "Attic", "archived");
    await s.task(ws.id, web.id, "Open one");
    await s.task(ws.id, web.id, "Open two");
    await s.task(ws.id, web.id, "Done", { done: true });
    const list = await projects.list(s.ctx(ws.id));
    assert.deepEqual(list.map((p) => [p.key, p.openTaskCount]), [["APP", 0], ["WEB", 2]]);
    assert.deepEqual((await projects.list(s.ctx(ws.id), "archived")).map((p) => p.key), ["OLD"]);
  });

  test("every project is an entity: type and id", async () => {
    const [first] = await projects.list(s.ctx(ws.id));
    assert.equal(first.type, "project");
    assert.match(first.id, /^[0-9a-f-]{36}$/);
  });

  test("get: by id or by key", async () => {
    const byKey = await projects.get(s.ctx(ws.id), "WEB");
    assert.equal(byKey?.name, "Website");
    const byId = await projects.get(s.ctx(ws.id), byKey!.id);
    assert.deepEqual(byId, byKey);
    assert.equal(await projects.get(s.ctx(ws.id), "NOPE"), null);
  });

  test("another workspace's project is not there, by id or by key", async () => {
    const theirs = await s.project(other.id, "THEIRS", "Theirs");
    assert.equal(await projects.get(s.ctx(ws.id), "THEIRS"), null);
    assert.equal(await projects.get(s.ctx(ws.id), theirs.id), null);
    assert.ok(!(await projects.list(s.ctx(ws.id))).some((p) => p.id === theirs.id));
  });

  test("keys are per workspace", async () => {
    const mine = await projects.create(s.ctx(ws.id, people[0].id), "THEIRS", "Mine too");
    assert.equal(mine.key, "THEIRS");
    assert.equal((await projects.get(s.ctx(other.id), "THEIRS"))?.name, "Theirs");
  });

  test("rename changes the name only", async () => {
    const was = (await projects.get(s.ctx(ws.id), "APP"))!;
    const renamed = await projects.rename(s.ctx(ws.id), was.id, "Mobile app");
    assert.deepEqual(renamed, { ...was, name: "Mobile app" });
  });

  test("a rename does not reach another workspace's project of the same id", async () => {
    const theirs = (await projects.get(s.ctx(other.id), "THEIRS"))!;
    await projects.rename(s.ctx(ws.id), theirs.id, "Taken over");
    assert.equal((await projects.get(s.ctx(other.id), theirs.id))?.name, "Theirs");
  });

  test("archive records when and who; restore clears both", async () => {
    const app = (await projects.get(s.ctx(ws.id), "APP"))!;
    const archived = await projects.archive(s.ctx(ws.id, people[1].id), app.id);
    assert.equal(archived.status, "archived");
    assert.equal(archived.archivedBy, people[1].id);
    assert.ok(archived.archivedAt && Date.parse(archived.archivedAt) <= Date.now() + 1000);
    assert.ok((await projects.list(s.ctx(ws.id), "archived")).some((p) => p.id === app.id));
    const restored = await projects.restore(s.ctx(ws.id), app.id);
    assert.equal(restored.status, "active");
    assert.equal(restored.archivedAt, null);
    assert.equal(restored.archivedBy, null);
  });

  test("create: an empty active project; a taken key is refused by the database", async () => {
    const made = await projects.create(s.ctx(ws.id, people[0].id), "NEW", "Fresh start");
    assert.equal(made.status, "active");
    assert.equal(made.openTaskCount, 0);
    await assert.rejects(projects.create(s.ctx(ws.id, people[0].id), "NEW", "Again"), (error: { code?: string }) => error.code === "23505");
  });

  test("a key must look like a key", async () => {
    await assert.rejects(projects.create(s.ctx(ws.id, people[0].id), "lower", "Lower"), (error: { code?: string }) => error.code === "23514");
  });
});
