// The encoder's and codec's shapes on made-up ids; the shared golden vectors are the gate's
// (H3-vectors runs src/vectors.ts against registry/key_vectors.yaml and keys.py).

import assert from "node:assert/strict";
import { test } from "node:test";
import { CodecError, decode, encode, fromHex, parseCounter, tagFor, toHex } from "../src/codec.ts";
import * as keys from "../src/keys.ts";

test("builders", () => {
  assert.equal(keys.onlineKey("customer_core", "d_0001"), "fl:customer_core:d_0001");
  assert.equal(keys.bucketKey("zone_demand", "z_test_01"), "fl:st:zone_demand:z_test_01");
  assert.equal(keys.stateKey("cursor", "orders"), "fl:_sys:cursor:orders");
  assert.equal(keys.stateKey("key_format"), "fl:_sys:key_format");
  assert.equal(keys.counterField("zone_orders_today", "20251110", "count"), "zone_orders_today|20251110|count");
  assert.deepEqual(keys.parseCounterField("a|20251110|count"), ["a", "20251110", "count"]);
  assert.equal(keys.parseCounterField("a|b"), null);
});

test("decodeKey", () => {
  assert.deepEqual(keys.decodeKey("fl:customer_core:d_0001"), {
    kind: "values", view: "customer_core", entity: "d_0001", version: 1, parts: [],
  });
  assert.equal(keys.decodeKey("fl:st:zone_demand:a:b")?.entity, "a:b");
  assert.deepEqual(keys.decodeKey("fl:_sys:cursor:orders"), {
    kind: "system", view: null, entity: null, version: null, parts: ["cursor", "orders"],
  });
  for (const bad of ["", "fl", "fl:customer_core", "fl:st:zone_demand", "xx:a:b"]) assert.equal(keys.decodeKey(bad), null, bad);
});

test("build round trip and glob escaping", () => {
  for (const id of ["d_0001", "d_0001:a", "we*ird?[id]", "back\\slash", "ünï"]) {
    for (const key of [keys.onlineKey("v", id), keys.bucketKey("v", id)]) {
      const d = keys.decodeKey(key)!;
      assert.equal(d.entity, id);
      assert.equal(keys.build(d), key);
    }
  }
  assert.equal(keys.globEscape("a*b?[c]\\"), "a\\*b\\?\\[c\\]\\\\");
  assert.deepEqual(keys.entityPatterns("v", "d_*1"), ["fl:v:*d_\\*1*", "fl:st:v:*d_\\*1*"]);
});

test("slots", () => {
  const batch = keys.slotOf({ name: "test_visits_30d", version: 1, view: "test_core", mode: "batch", online: true })!;
  assert.deepEqual(batch.value, ["fl:test_core:{entity}", "test_visits_30d"]);
  assert.deepEqual(batch.cutoff, ["fl:test_core:{entity}", "_ts"]);
  const stream = keys.slotOf({ name: "t", version: 1, view: "test_depot", mode: "streaming", online: true })!;
  assert.deepEqual(stream, { counters: ["fl:st:test_depot:{entity}", "t|{day}|{input}"] });
  assert.equal(keys.slotOf({ name: "t", version: 1, view: "v", mode: "batch", online: false }), null);
  assert.deepEqual(keys.fill(stream.counters, "z_test_01", "20251110", "count"), ["fl:st:test_depot:z_test_01", "t|20251110|count"]);
  assert.deepEqual(keys.fill(["fl:v:{entity}", "f"], "{day}", "20251110"), ["fl:v:{day}", "f"]);
  assert.ok(keys.sameSlot(batch, { cutoff: batch.cutoff, value: batch.value }));
  assert.ok(!keys.sameSlot(batch, stream));
  assert.equal(keys.slotText(stream), "counters fl:st:test_depot:{entity} t|{day}|{input}");
});

test("codec encode", () => {
  const cases: [unknown, string, string][] = [
    [12, "int", "49000000000000000c"],
    [-1, "int", "49ffffffffffffffff"],
    [9400, "money", "4d00000000000024b8"],
    [4150.0, "float64", "4640b0360000000000"],
    [true, "bool", "4201"],
    [false, "bool", "4200"],
    ["z_test_01", "string", "537a5f746573745f3031"],
    [null, "int", "4e"],
  ];
  for (const [value, dtype, hex] of cases) assert.equal(toHex(encode(value as never, dtype)), hex, `${value} ${dtype}`);
  assert.throws(() => encode(1, "decimal"), CodecError);
});

test("codec decode", () => {
  assert.equal(decode(fromHex("49000000000000000c")), 12);
  assert.equal(decode(fromHex("4640b0360000000000")), 4150);
  assert.equal(decode(fromHex("4202")), false);
  assert.equal(decode(fromHex("53c3bc")), "ü");
  assert.equal(decode(fromHex("4e")), null);
  assert.equal(decode(null), null);
  assert.equal(decode(fromHex("497fffffffffffffff")), 9223372036854775807n);
  for (const bad of ["", "58", "4900", "46000000"]) assert.throws(() => decode(fromHex(bad)), CodecError, bad);
  assert.equal(tagFor("money"), "M");
  assert.equal(tagFor("decimal"), null);
  assert.equal(parseCounter(new TextEncoder().encode("-3")), -3);
  assert.throws(() => parseCounter(new TextEncoder().encode("I")), CodecError);
});
