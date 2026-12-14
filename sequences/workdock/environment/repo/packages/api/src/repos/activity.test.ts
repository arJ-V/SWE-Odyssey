// owns: (none: the test reads and writes through the repositories it tests; fixtures come from ../db/scratch.ts)
// The activity log and the members repository on a scratch database (docs/runbooks/testing.md):
// what an event keeps, how the log is read and paged, and members as the log names them.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { ROLES } from "@workdock/shared";
import { scratchDatabase, type Person, type Scratch } from "../db/scratch.js";
import * as activity from "./activity.js";
import * as members from "./members.js";

const [OWNER, ADMIN, MEMBER, GUEST] = ROLES;

let s: Scratch;
let ws: { id: string };
let other: { id: string };
let people: Person[];

before(async () => {
  s = await scratchDatabase("activity");
  people = await s.people(4);
  ws = await s.workspace("test-activity");
  other = await s.workspace("test-activity-other");
  await s.member(ws.id, people[0], OWNER);
  await s.member(ws.id, people[1], ADMIN);
  await s.member(ws.id, people[2], GUEST);
  await s.member(other.id, people[3], MEMBER);
});

after(async () => {
  await s?.close();
});

describe("members", () => {
  test("listed by name, as memberships", async () => {
    const list = await members.list(s.ctx(ws.id));
    assert.equal(list.length, 3);
    const names = list.map((m) => m.displayName);
    assert.deepEqual(names, [...names].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)));
    for (const m of list) {
      assert.equal(m.type, "membership");
      assert.ok(m.email.includes("@"));
    }
  });

  test("get: a member of this workspace only", async () => {
    assert.equal((await members.get(s.ctx(ws.id), people[1].id))?.role, ADMIN);
    assert.equal(await members.get(s.ctx(ws.id), people[3].id), null);
  });

  test("setRole changes the role here and nowhere else", async () => {
    const changed = await members.setRole(s.ctx(ws.id), people[2].id, MEMBER);
    assert.equal(changed?.role, MEMBER);
    assert.equal(await members.setRole(s.ctx(ws.id), people[3].id, OWNER), null);
    assert.equal((await members.get(s.ctx(other.id), people[3].id))?.role, MEMBER);
  });
});

describe("the activity log", () => {
  test("an event keeps who, what, via, the entity and the values before and after", async () => {
    await activity.record(s.ctx(ws.id, people[0].id), {
      actorId: people[0].id,
      action: "labels.create",
      via: "macros.run",
      viaId: "m-1",
      entity: "label",
      entityId: "l-1",
      before: null,
      after: { type: "label", id: "l-1", name: "bug" },
      detail: { name: "bug" },
    });
    const [event] = await activity.list(s.ctx(ws.id), { entity: "label" });
    assert.equal(event.type, "activity_event");
    assert.equal(event.actorId, people[0].id);
    assert.equal(event.actorName, people[0].name);
    assert.equal(event.action, "labels.create");
    assert.equal(event.via, "macros.run");
    assert.equal(event.viaId, "m-1");
    assert.equal(event.entityId, "l-1");
    assert.equal(event.before, null);
    assert.deepEqual(event.after, { type: "label", id: "l-1", name: "bug" });
  });

  test("a change by the system has no actor and no name", async () => {
    await activity.record(s.ctx(ws.id), { actorId: null, action: "repair", entity: "project", entityId: "p-9" });
    const [event] = await activity.list(s.ctx(ws.id), { entity: "project", entityId: "p-9" });
    assert.equal(event.actorId, null);
    assert.equal(event.actorName, null);
  });

  test("settings kept as key and value carry their key", async () => {
    await activity.record(s.ctx(ws.id, people[1].id), {
      actorId: people[1].id, action: "settings.change", entity: "setting", key: "display_name", before: "Old", after: "New",
    });
    const [event] = await activity.list(s.ctx(ws.id), { entity: "setting" });
    assert.equal(event.key, "display_name");
    assert.equal(event.before, "Old");
    assert.equal(event.after, "New");
  });

  test("newest first, paged with before, limited", async () => {
    for (let i = 0; i < 5; i++) {
      await activity.record(s.ctx(ws.id, people[1].id), { actorId: people[1].id, action: "tasks.update", entity: "page", entityId: `t-${i}` });
    }
    const first = await activity.list(s.ctx(ws.id), { entity: "page", limit: 2 });
    assert.deepEqual(first.map((e) => e.entityId), ["t-4", "t-3"]);
    const next = await activity.list(s.ctx(ws.id), { entity: "page", limit: 2, before: first[1].id });
    assert.deepEqual(next.map((e) => e.entityId), ["t-2", "t-1"]);
  });

  test("since leaves out what happened before", async () => {
    const later = new Date(Date.now() + 60_000).toISOString();
    assert.deepEqual(await activity.list(s.ctx(ws.id), { since: later }), []);
  });

  test("one workspace's log is its own", async () => {
    await activity.record(s.ctx(other.id, people[3].id), { actorId: people[3].id, action: "elsewhere", entity: "page", entityId: "x" });
    assert.ok(!(await activity.list(s.ctx(ws.id), { limit: 100 })).some((e) => e.action === "elsewhere"));
    assert.equal((await activity.list(s.ctx(other.id))).length, 1);
  });

  test("a rolled back change leaves nothing in the log", async () => {
    await assert.rejects(
      s.transaction(ws.id, people[0].id, async (ctx) => {
        await activity.record(ctx, { actorId: people[0].id, action: "doomed", entity: "page", entityId: "d" });
        throw new Error("the command failed");
      }),
      /the command failed/,
    );
    assert.ok(!(await activity.list(s.ctx(ws.id), { limit: 100 })).some((e) => e.action === "doomed"));
  });
});
