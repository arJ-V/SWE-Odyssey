/// <reference types="node" />
// The normalized cache (ADR 0004): entities stored once by `type:id`, so a write's answer updates
// every view that shows the entity; queries refetched by family, in their workspace. Run from source
// (`pnpm test:client`); the store is the app's one instance, so each test uses keys of its own and
// the store is cleared between tests.
import assert from "node:assert/strict";
import { afterEach, describe, test } from "node:test";
import { keyId, keys } from "./keys";
import { store } from "./store";

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

function served<T>(value: T) {
  let calls = 0;
  const fetcher = async () => {
    calls++;
    return structuredClone(value);
  };
  return { fetcher, calls: () => calls };
}

afterEach(() => store.clear());

describe("entities", () => {
  test("a query's answer reads back as it was served", async () => {
    const key = keys.projectsList("ws1", "active");
    const list = [{ type: "project", id: "p1", name: "Website", meta: { open: 2 } }];
    store.watch(key, served(list).fetcher);
    await settle();
    assert.deepEqual(store.read(keyId(key)), { status: "ready", data: list, error: undefined });
  });

  test("one entity, two queries: a write's answer updates both", async () => {
    const list = keys.projectsList("ws1", "active");
    const detail = keys.projectDetail("ws1", "WEB");
    store.watch(list, served([{ type: "project", id: "p1", name: "Website" }]).fetcher);
    store.watch(detail, served({ type: "project", id: "p1", name: "Website" }).fetcher);
    await settle();
    store.ingest({ type: "project", id: "p1", name: "Website relaunch" });
    assert.equal((store.read(keyId(list)).data as { name: string }[])[0].name, "Website relaunch");
    assert.equal((store.read(keyId(detail)).data as { name: string }).name, "Website relaunch");
  });

  test("entities nested in an answer are entities too", async () => {
    const key = keys.tasksByProject("ws1", "p1");
    store.watch(key, served([{ type: "task", id: "t1", title: "A", labels: [{ type: "label", id: "l1", name: "bug" }] }]).fetcher);
    await settle();
    store.ingest({ type: "label", id: "l1", name: "defect" });
    const [task] = store.read(keyId(key)).data as { labels: { name: string }[] }[];
    assert.equal(task.labels[0].name, "defect");
  });

  test("an object without a type, or without an id, is plain data", async () => {
    const key = keys.membersList("ws1");
    store.watch(key, served([{ id: "x", name: "no type" }, { type: "note", name: "no id" }]).fetcher);
    await settle();
    store.ingest({ id: "x", name: "changed" });
    assert.deepEqual(store.read(keyId(key)).data, [{ id: "x", name: "no type" }, { type: "note", name: "no id" }]);
  });

  test("same id, different type: different entities", async () => {
    const a = keys.projectDetail("ws1", "A");
    const b = keys.workspace("ws1");
    store.watch(a, served({ type: "project", id: "1", name: "Project one" }).fetcher);
    store.watch(b, served({ type: "workspace", id: "1", name: "Workspace one" }).fetcher);
    await settle();
    assert.equal((store.read(keyId(a)).data as { name: string }).name, "Project one");
    assert.equal((store.read(keyId(b)).data as { name: string }).name, "Workspace one");
  });

  test("an entity that refers to itself reads without looping", async () => {
    const key = keys.projectDetail("ws1", "SELF");
    store.watch(key, served({ type: "project", id: "s", parent: { type: "project", id: "s" } }).fetcher);
    await settle();
    const data = store.read(keyId(key)).data as { parent: { id: string } };
    assert.equal(data.parent.id, "s");
  });
});

describe("queries", () => {
  test("an unknown query is loading", () => {
    assert.equal(store.read("nothing").status, "loading");
  });

  test("a failed fetch is an error with its reason", async () => {
    const key = keys.tokensList("ws1", "mine", false);
    store.watch(key, async () => {
      throw new Error("offline");
    });
    await settle();
    const state = store.read(keyId(key));
    assert.equal(state.status, "error");
    assert.equal((state.error as Error).message, "offline");
  });

  test("two views of one query share one fetch", async () => {
    const key = keys.labelsList("ws1");
    const source = served([]);
    store.watch(key, source.fetcher);
    store.watch(key, source.fetcher);
    await settle();
    assert.equal(source.calls(), 1);
  });

  test("invalidate refetches the family's active queries in that workspace only", async () => {
    const mine = keys.projectsList("ws1", "active");
    const theirs = keys.projectsList("ws2", "active");
    const other = keys.membersList("ws1");
    const [a, b, c] = [served([]), served([]), served([])];
    store.watch(mine, a.fetcher);
    store.watch(theirs, b.fetcher);
    store.watch(other, c.fetcher);
    await settle();
    await store.invalidate(["projects.list"], "ws1");
    assert.deepEqual([a.calls(), b.calls(), c.calls()], [2, 1, 1]);
  });

  test("global queries (no workspace) follow an invalidation in any workspace", async () => {
    const me = keys.me();
    const source = served({ type: "me", id: "u1" });
    store.watch(me, source.fetcher);
    await settle();
    await store.invalidate(["me"], "ws9");
    assert.equal(source.calls(), 2);
  });

  test("a query nobody shows is not refetched; it is fetched again when shown", async () => {
    const key = keys.templatesList("ws1");
    const source = served([]);
    const stop = store.watch(key, source.fetcher);
    await settle();
    stop();
    await store.invalidate(["templates.list"], "ws1");
    assert.equal(source.calls(), 1);
    store.watch(key, source.fetcher);
    await settle();
    assert.equal(source.calls(), 2);
  });

  test("subscribers hear about every change", async () => {
    let heard = 0;
    const stop = store.subscribe(() => heard++);
    store.ingest({ type: "project", id: "p" });
    stop();
    store.ingest({ type: "project", id: "p" });
    assert.equal(heard, 1);
  });

  test("keys: same family, workspace and parameters, same id", () => {
    assert.equal(keyId(keys.projectsList("ws1", "active")), keyId(keys.projectsList("ws1", "active")));
    assert.notEqual(keyId(keys.projectsList("ws1", "active")), keyId(keys.projectsList("ws1", "archived")));
    assert.notEqual(keyId(keys.projectsList("ws1", "active")), keyId(keys.projectsList("ws2", "active")));
  });
});
