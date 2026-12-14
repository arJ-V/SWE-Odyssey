// Who is told about a change (docs/adr/0012-notifications.md), on a scratch database: every change
// the activity log records is offered to the notification rules in its transaction, so the tests
// record changes the way the dispatcher and the routes do and read the Inbox that results.
import assert from "node:assert/strict";
import { after, before, beforeEach, describe, test } from "node:test";
import { ROLES, handleOf, type Comment, type Project } from "@workdock/shared";
import { scratchDatabase, type Person, type Scratch } from "../db/scratch.js";
import { inSavepoint } from "../db/tenant.js";
import * as activity from "../repos/activity.js";
import * as comments from "../repos/comments.js";
import * as notifications from "../repos/notifications.js";
import * as projects from "../repos/projects.js";
import * as tasks from "../repos/tasks.js";
import * as watchers from "../repos/watchers.js";

const [OWNER, ADMIN, MEMBER, GUEST] = ROLES;
const MEMBERSHIP = "00000000-0000-4000-8000-0000000000e1";

let s: Scratch;
let ws: { id: string };
let people: Person[];
let actor: Person;
let project: { id: string; key: string };

const ctx = (p: Person) => s.ctx(ws.id, p.id);
const inbox = async (p: Person) => notifications.list(ctx(p), p.id, { limit: 100 });
const mention = (p: Person) => ({ userId: p.id, handle: handleOf(p.email) });

async function recordComment(by: Person, action: string, comment: Comment, was: Comment | null = null) {
  await activity.record(ctx(by), { actorId: by.id, action, entity: "comment", entityId: comment.id, before: was, after: comment });
}

async function recordTask(by: Person, action: string, id: string, was: unknown, now: unknown) {
  await activity.record(ctx(by), { actorId: by.id, action, entity: "task", entityId: id, before: was, after: now });
}

async function archive(by: Person, id: string): Promise<Project> {
  const was = (await projects.get(ctx(by), id))!;
  const now = await projects.archive(ctx(by), id);
  await activity.record(ctx(by), { actorId: by.id, action: "core.project.archive", entity: "project", entityId: id, before: was, after: now });
  return now;
}

async function restore(by: Person, id: string): Promise<void> {
  const was = (await projects.get(ctx(by), id))!;
  const now = await projects.restore(ctx(by), id);
  await activity.record(ctx(by), { actorId: by.id, action: "core.project.restore", entity: "project", entityId: id, before: was, after: now });
}

before(async () => {
  s = await scratchDatabase("notify");
  people = await s.people(6);
  actor = people[0];
  ws = await s.workspace("test-notify");
  await s.member(ws.id, people[0], OWNER);
  await s.member(ws.id, people[1], ADMIN);
  await s.member(ws.id, people[2], MEMBER);
  await s.member(ws.id, people[3], MEMBER);
  await s.member(ws.id, people[4], GUEST);
  // people[5] is not a member.
  project = await s.project(ws.id, "WEB", "Website");
});

beforeEach(async () => {
  await s.sql("DELETE FROM notification_outbox WHERE workspace_id = $1", [ws.id]);
});

after(async () => {
  await s?.close();
});

describe("assigned", () => {
  test("the person a task is newly assigned to, by someone else", async () => {
    const made = await tasks.create(ctx(actor), project.id, { title: "Fix the footer" });
    const now = (await tasks.update(ctx(actor), made.id, { assigneeId: people[2].id }))!;
    await recordTask(actor, "tasks.update", made.id, made, now);
    const [n] = await inbox(people[2]);
    assert.equal(n.kind, "assigned");
    assert.equal(n.actorId, actor.id);
    assert.equal(n.title, "Fix the footer");
    assert.equal(n.projectKey, "WEB");
    assert.equal(n.taskId, made.id);
    assert.equal(n.readAt, null);
  });

  test("nobody is told about their own change, nor about an assignment that did not change", async () => {
    const made = await tasks.create(ctx(people[2]), project.id, { title: "Mine", assigneeId: people[2].id });
    await recordTask(people[2], "tasks.create", made.id, null, made);
    const renamed = (await tasks.update(ctx(actor), made.id, { title: "Mine, renamed" }))!;
    await recordTask(actor, "tasks.update", made.id, made, renamed);
    assert.deepEqual(await inbox(people[2]), []);
  });

  test("a task made assigned to someone tells them", async () => {
    const made = await tasks.create(ctx(actor), project.id, { title: "For you", assigneeId: people[3].id });
    await recordTask(actor, "tasks.create", made.id, null, made);
    assert.deepEqual((await inbox(people[3])).map((n) => n.kind), ["assigned"]);
  });
});

describe("mentions and comments", () => {
  test("the people a comment mentions, members only; the assignee hears of a comment they are not mentioned in", async () => {
    const task = await tasks.create(ctx(actor), project.id, { title: "Discuss", assigneeId: people[3].id });
    const comment = await comments.add(ctx(actor), task.id, project.id, "Ideas, @a @b?", [mention(people[1]), mention(people[5])]);
    await recordComment(actor, "comments.add", comment);
    const told = await inbox(people[1]);
    assert.deepEqual(told.map((n) => n.kind), ["mention"]);
    assert.equal(told[0].excerpt, "Ideas, @a @b?");
    assert.deepEqual(await inbox(people[5]), [], "not a member");
    assert.deepEqual((await inbox(people[3])).map((n) => n.kind), ["comment"]);
    assert.deepEqual(await inbox(actor), [], "not the author");
  });

  test("an assignee who is mentioned hears of it once, as a mention", async () => {
    const task = await tasks.create(ctx(actor), project.id, { title: "Ask", assigneeId: people[2].id });
    const comment = await comments.add(ctx(actor), task.id, project.id, "@c over to you", [mention(people[2])]);
    await recordComment(actor, "comments.add", comment);
    assert.deepEqual((await inbox(people[2])).map((n) => n.kind), ["mention"]);
  });

  test("an edit tells only the people it newly mentions; deleting the comment takes them back", async () => {
    const task = await tasks.create(ctx(actor), project.id, { title: "Edit me" });
    const first = await comments.add(ctx(actor), task.id, project.id, "@a", [mention(people[1])]);
    await recordComment(actor, "comments.add", first);
    const edited = (await comments.edit(ctx(actor), first.id, "@a and @c", [mention(people[1]), mention(people[2])]))!;
    await recordComment(actor, "comments.edit", edited, first);
    assert.equal((await inbox(people[1])).length, 1, "told once, not again for the edit");
    assert.equal((await inbox(people[2])).length, 1);
    const removed = (await comments.remove(ctx(actor), first.id))!;
    await recordComment(actor, "comments.delete", removed, edited);
    assert.deepEqual(await inbox(people[1]), []);
    assert.deepEqual(await inbox(people[2]), []);
  });
});

describe("watched projects", () => {
  test("watchers are told once each of an archive and of a restore, never the person who did it", async () => {
    const watched = await s.project(ws.id, "WATCH", "Watched");
    for (const p of [people[1], people[2], actor]) await watchers.watch(ctx(p), watched.id, p.id);
    assert.equal(await watchers.watch(ctx(people[1]), watched.id, people[1].id), false, "already watching");
    await archive(actor, watched.id);
    for (const p of [people[1], people[2]]) {
      assert.deepEqual((await inbox(p)).map((n) => [n.kind, n.projectKey, n.title]), [["project_archived", "WATCH", "Watched"]]);
    }
    assert.deepEqual(await inbox(actor), []);
    await restore(actor, watched.id);
    assert.deepEqual((await inbox(people[1])).map((n) => n.kind), ["project_restored", "project_archived"]);
  });

  test("a change that is undone in its savepoint tells nobody, and the rest of the transaction goes on", async () => {
    const kept = await s.project(ws.id, "KEEP", "Kept");
    const undone = await s.project(ws.id, "UNDO", "Undone");
    for (const id of [kept.id, undone.id]) await watchers.watch(ctx(people[2]), id, people[2].id);
    await s.transaction(ws.id, actor.id, async (t) => {
      for (const id of [kept.id, undone.id]) {
        const result = await inSavepoint(t.db, "step", async () => {
          const was = (await projects.get(t, id))!;
          const now = await projects.archive(t, id);
          await activity.record(t, { actorId: actor.id, action: "core.project.archive", via: "test", entity: "project", entityId: id, before: was, after: now });
          if (id === undone.id) throw new Error("refused");
          return now;
        });
        assert.equal(result.ok, id === kept.id);
      }
    });
    assert.deepEqual((await inbox(people[2])).map((n) => n.projectKey), ["KEEP"]);
    assert.equal((await projects.get(ctx(actor), undone.id))?.status, "active");
  });

  test("a watcher who left the workspace is not told", async () => {
    const left = await s.project(ws.id, "LEFT", "Left");
    await watchers.watch(ctx(people[5]), left.id, people[5].id);
    await archive(actor, left.id);
    assert.deepEqual(await inbox(people[5]), []);
  });

  test("watching state and lists", async () => {
    const p = await s.project(ws.id, "STATE", "State");
    await watchers.watch(ctx(people[3]), p.id, people[3].id);
    assert.deepEqual(await watchers.state(ctx(people[3]), p.id, people[3].id), { watching: true, watchers: 1 });
    assert.ok((await watchers.watchedBy(ctx(people[3]), people[3].id)).some((w) => w.projectId === p.id));
    assert.equal(await watchers.unwatch(ctx(people[3]), p.id, people[3].id), true);
    assert.deepEqual(await watchers.state(ctx(people[3]), p.id, people[3].id), { watching: false, watchers: 0 });
  });
});

describe("role changes", () => {
  test("the person whose role someone else changed", async () => {
    await activity.record(ctx(actor), {
      actorId: actor.id, action: "members.role", entity: "membership", entityId: MEMBERSHIP,
      before: { role: MEMBER }, after: { role: ADMIN }, detail: { userId: people[3].id },
    });
    const [n] = await inbox(people[3]);
    assert.equal(n.kind, "role_changed");
    assert.equal(n.roleBefore, MEMBER);
    assert.equal(n.roleAfter, ADMIN);
  });

  test("no change of role, no notice", async () => {
    await activity.record(ctx(actor), {
      actorId: actor.id, action: "members.role", entity: "membership", entityId: MEMBERSHIP,
      before: { role: MEMBER }, after: { role: MEMBER }, detail: { userId: people[3].id },
    });
    assert.deepEqual(await inbox(people[3]), []);
  });
});

describe("preferences and the Inbox", () => {
  test("a muted kind is not written; the others are", async () => {
    await notifications.savePreferences(ctx(people[4]), people[4].id, { muted: ["assigned"] });
    assert.deepEqual((await notifications.preferences(ctx(people[4]), people[4].id)).muted, ["assigned"]);
    const made = await tasks.create(ctx(actor), project.id, { title: "Muted", assigneeId: people[4].id });
    await recordTask(actor, "tasks.create", made.id, null, made);
    assert.deepEqual(await inbox(people[4]), []);
    const comment = await comments.add(ctx(actor), made.id, project.id, "@e", [mention(people[4])]);
    await recordComment(actor, "comments.add", comment);
    assert.deepEqual((await inbox(people[4])).map((n) => n.kind), ["mention"]);
  });

  test("preferences keep what a change leaves out", async () => {
    await notifications.savePreferences(ctx(people[4]), people[4].id, { digest: "off" });
    const now = await notifications.preferences(ctx(people[4]), people[4].id);
    assert.equal(now.digest, "off");
    assert.deepEqual(now.muted, ["assigned"]);
  });

  test("count, read and unread", async () => {
    for (const title of ["One", "Two", "Three"]) {
      const made = await tasks.create(ctx(actor), project.id, { title, assigneeId: people[2].id });
      await recordTask(actor, "tasks.create", made.id, null, made);
    }
    const list = await inbox(people[2]);
    assert.deepEqual(list.map((n) => n.title), ["Three", "Two", "One"]);
    assert.deepEqual(await notifications.count(ctx(people[2]), people[2].id), { unread: 3, latestId: list[0].id });
    assert.equal(await notifications.markRead(ctx(people[2]), people[2].id, { ids: [list[2].id] }), 1);
    assert.equal((await notifications.count(ctx(people[2]), people[2].id)).unread, 2);
    assert.equal(await notifications.markRead(ctx(people[2]), people[2].id, { upTo: list[0].id }), 2);
    assert.equal((await notifications.count(ctx(people[2]), people[2].id)).unread, 0);
    assert.equal(await notifications.markUnread(ctx(people[2]), people[2].id, list[1].id), true);
    assert.deepEqual((await notifications.list(ctx(people[2]), people[2].id, { unread: true })).map((n) => n.title), ["Two"]);
  });

  test("nobody reads or marks another person's notifications", async () => {
    const made = await tasks.create(ctx(actor), project.id, { title: "Private", assigneeId: people[2].id });
    await recordTask(actor, "tasks.create", made.id, null, made);
    const theirs = await inbox(people[2]);
    assert.equal(theirs.length, 1);
    assert.equal(await notifications.markRead(ctx(people[3]), people[3].id, { ids: theirs.map((n) => n.id) }), 0);
    assert.equal((await notifications.count(ctx(people[2]), people[2].id)).unread, 1);
  });

  test("hidden kinds are neither listed nor counted", async () => {
    const task = await tasks.create(ctx(actor), project.id, { title: "Hidden" });
    const comment = await comments.add(ctx(actor), task.id, project.id, "@d", [mention(people[3])]);
    await recordComment(actor, "comments.add", comment);
    assert.deepEqual(await notifications.list(ctx(people[3]), people[3].id, { hidden: ["mention", "comment"] }), []);
    assert.equal((await notifications.count(ctx(people[3]), people[3].id, ["mention"])).unread, 0);
    assert.equal((await notifications.count(ctx(people[3]), people[3].id)).unread, 1);
  });
});
