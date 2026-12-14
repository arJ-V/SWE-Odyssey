// The reader against an in-memory store. Fixtures place every version with the encoder itself, so
// these tests hold in any key format.

import assert from "node:assert/strict";
import { test } from "node:test";
import { board } from "../src/board.ts";
import { Catalog, type Doc } from "../src/catalog.ts";
import { encode } from "../src/codec.ts";
import * as keys from "../src/keys.ts";
import { KeyFormatError, Reader, SlotMismatchError, UnsupportedError, houseNow, utcDays } from "../src/reader.ts";
import { MapStore, globMatch } from "../src/store.ts";

const NOW = new Date("2025-11-12T06:00:00Z");

function doc(ref: string, view: string, version: Doc["version"], locked = true): Doc {
  const [name, k] = [ref.split("@")[0], Number(ref.split("@")[1])];
  const slot = keys.slotOf({ name, version: k, view, mode: version.mode ?? "batch", online: version.online ?? true });
  return { ref, feature: { entity: "customer", view }, version: { online: true, ...version }, lock: locked ? { sha256: "x", slot } : null };
}

const visits = doc("test_visits_30d@1", "test_core", { mode: "batch", dtype: "int", missing_value_policy: "zero", window: "30d" });
const basket = doc("test_basket_30d@1", "test_core", { mode: "batch", dtype: "float64", missing_value_policy: "constant", window: "30d" });
const pickups = doc("zone_orders_today@1", "zone_demand", {
  mode: "streaming", dtype: "int", missing_value_policy: "zero", window: "1d", stream: { inputs: ["count"], aggregation: "sum" },
});
const items = doc("test_items_3d@1", "test_depot", {
  mode: "streaming", dtype: "int", missing_value_policy: "zero", window: "3d", stream: { inputs: ["picked", "returned"], aggregation: "sum" },
});

function put(store: MapStore, d: Doc, id: string, value: unknown, cutoff?: Date): void {
  const v = Catalog.fromDocs([d]).version(d.ref);
  const [k, f] = keys.fill(v.slot!.value, id);
  store.hset(k, f, encode(value as never, d.version.dtype!));
  if (cutoff) {
    const [ck, cf] = keys.fill(v.slot!.cutoff, id);
    store.hset(ck, cf, encode(cutoff.getTime(), "int"));
  }
}

function count(store: MapStore, d: Doc, id: string, day: string, input: string, n: number): void {
  const v = Catalog.fromDocs([d]).version(d.ref);
  const [k, f] = keys.fill(v.slot!.counters, id, day, input);
  store.hset(k, f, String(n));
}

test("batch values, cutoffs and missing values", async () => {
  const store = new MapStore();
  const cut = new Date("2025-11-12T00:00:00Z");
  put(store, visits, "d_0001", 12, cut);
  put(store, basket, "d_0001", 2500.5, cut);
  put(store, visits, "d_0002", null, cut);
  const reader = new Reader(store, Catalog.fromDocs([visits, basket]), () => NOW);
  const rows = await reader.get(["d_0001", "d_0002", "d_0003"], ["test_visits_30d@1", "test_basket_30d@1"]);
  assert.equal(rows.d_0001["test_visits_30d@1"].value, 12);
  assert.equal(rows.d_0001["test_visits_30d@1"].cutoff?.getTime(), cut.getTime());
  assert.equal(rows.d_0001["test_basket_30d@1"].value, 2500.5);
  assert.deepEqual(
    { value: rows.d_0002["test_visits_30d@1"].value, present: rows.d_0002["test_visits_30d@1"].present },
    { value: null, present: false },
  );
  assert.equal(rows.d_0002["test_visits_30d@1"].cutoff?.getTime(), cut.getTime());
  const absent = rows.d_0003["test_basket_30d@1"];
  assert.deepEqual([absent.value, absent.present, absent.policy, absent.cutoff], [null, false, "constant", null]);
});

test("streaming windows are whole UTC days", async () => {
  const store = new MapStore();
  count(store, pickups, "z_test_01", "20251112", "count", 5);
  count(store, pickups, "z_test_01", "20251111", "count", 40);
  count(store, items, "z_test_01", "20251112", "picked", 3);
  count(store, items, "z_test_01", "20251111", "returned", -1);
  count(store, items, "z_test_01", "20251110", "picked", 10);
  count(store, items, "z_test_01", "20251109", "picked", 100);
  const reader = new Reader(store, Catalog.fromDocs([pickups, items]), () => NOW);
  const rows = await reader.get(["z_test_01", "z_test_02"], ["zone_orders_today@1", "test_items_3d@1"]);
  assert.equal(rows.z_test_01["zone_orders_today@1"].value, 5);
  assert.deepEqual(rows.z_test_01["zone_orders_today@1"].days, ["20251112"]);
  assert.equal(rows.z_test_01["test_items_3d@1"].value, 12);
  assert.deepEqual(rows.z_test_01["test_items_3d@1"].days, ["20251110", "20251111", "20251112"]);
  assert.deepEqual([rows.z_test_02["zone_orders_today@1"].value, rows.z_test_02["zone_orders_today@1"].present], [0, false]);
  assert.deepEqual(utcDays(new Date("2024-03-01T00:30:00Z"), 3), ["20240228", "20240229", "20240301"]);
});

test("refusals", async () => {
  const moved = doc("test_moved@1", "test_core", { mode: "batch", dtype: "int" });
  moved.lock!.slot = { value: ["fl:elsewhere:{entity}", "test_moved"], cutoff: ["fl:elsewhere:{entity}", "_ts"] };
  assert.throws(() => new Reader(new MapStore(), Catalog.fromDocs([visits, moved])), SlotMismatchError);
  const ratio = doc("test_rate@1", "test_depot", { mode: "streaming", window: "7d", stream: { inputs: ["num", "den"], aggregation: "ratio" } });
  assert.throws(() => new Reader(new MapStore(), Catalog.fromDocs([ratio])), UnsupportedError);
  const hours = doc("test_hours@1", "test_depot", { mode: "streaming", window: "24h", stream: { inputs: ["count"], aggregation: "sum" } });
  assert.throws(() => new Reader(new MapStore(), Catalog.fromDocs([hours])), UnsupportedError);
  const draft = doc("test_draft@1", "test_core", { mode: "batch", dtype: "int" }, false);
  const reader = new Reader(new MapStore(), Catalog.fromDocs([visits, draft]));
  await assert.rejects(reader.get(["d_0001"], ["test_draft@1"]), /not served/);
  await assert.rejects(reader.get(["d_0001"], ["nope@1"]), /not in the catalog/);
  assert.throws(() => Catalog.fromDocs([visits, visits]), /twice/);
});

test("key format", async () => {
  const store = new MapStore();
  const reader = new Reader(store, Catalog.fromDocs([]));
  await reader.checkKeyFormat();
  store.set(keys.stateKey("key_format"), String(keys.KEY_FORMAT));
  await reader.checkKeyFormat();
  store.set(keys.stateKey("key_format"), String(keys.KEY_FORMAT + 1));
  await assert.rejects(reader.checkKeyFormat(), KeyFormatError);
});

test("the board lists every zone with counters, sorted, with area totals", async () => {
  const store = new MapStore();
  count(store, pickups, "z_test_02", "20251112", "count", 4);
  count(store, pickups, "z_test_01", "20251112", "count", 7);
  count(store, pickups, "z_other_01", "20251111", "count", 9); // only yesterday: listed, 0 today
  store.set(keys.stateKey("cursor", "orders"), "3");
  const reader = new Reader(store, Catalog.fromDocs([pickups]), () => NOW);
  const b = await board(reader);
  assert.deepEqual(b.rows.map((r) => [r.zone, r.orders]), [["z_other_01", 0], ["z_test_01", 7], ["z_test_02", 4]]);
  assert.equal(b.day, "20251112");
  assert.deepEqual(b.areas, [{ area: "other", zones: 1, orders: 0 }, { area: "test", zones: 2, orders: 11 }]);
});

test("globMatch reads patterns as SCAN MATCH does", () => {
  const cases: [string, string, boolean][] = [
    ["fl:*", "fl:a:b", true],
    ["fl:v:*d_0001*", "fl:v:d_0001:2", true],
    ["fl:v:*d_00\\*1*", "fl:v:d_0001", false],
    ["fl:v:*d_00\\*1*", "fl:v:d_00*1", true],
    ["a?c", "ac", false],
    ["[^abc]x", "bx", false],
    ["[c-a]x", "bx", true],
    ["\\\\", "\\", true],
    ["", "", true],
  ];
  for (const [p, k, want] of cases) assert.equal(globMatch(p, k), want, `${p} ${k}`);
});

test("house clock", () => {
  const before = process.env.FEATURELY_NOW;
  try {
    process.env.FEATURELY_NOW = "2025-11-12T06:00:00Z";
    assert.equal(houseNow().getTime(), NOW.getTime());
    process.env.FEATURELY_NOW = "2025-11-12T06:00:00";
    assert.throws(() => houseNow(), /no zone/);
  } finally {
    if (before === undefined) delete process.env.FEATURELY_NOW;
    else process.env.FEATURELY_NOW = before;
  }
});
