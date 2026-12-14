// The shared vectors (sdk/go/relaysig/testdata/vectors.json): every implementation must reproduce
// the canonical string and the signature, and accept the request.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { canonical, sign, verify } from "../src/index.ts";

interface Vector {
  name: string;
  secret: string;
  secrets?: string[];
  delivery_id: string;
  t: number;
  headers: { name: string; value: string }[];
  body: string;
  canonical: string;
  signature: string;
  signatures?: string[];
}

const path = fileURLToPath(new URL("../../../go/relaysig/testdata/vectors.json", import.meta.url));
const vectors: Vector[] = JSON.parse(readFileSync(path, "utf8")).vectors;

test("there are vectors", () => {
  assert.ok(vectors.length > 0, `no vectors in ${path}`);
});

for (const v of vectors) {
  test(`vector "${v.name}"`, () => {
    const lines = (v.headers ?? []).map((h) => `${h.name.toLowerCase()}:${h.value.trim()}`).sort();
    const got = canonical(v.delivery_id, v.t, lines, Buffer.from(v.body, "utf8"));
    assert.equal(got, v.canonical, `vector "${v.name}": canonical string`);
    const secrets = v.secrets ?? [v.secret];
    const sigs = v.signatures ?? [v.signature];
    assert.equal(sign(secrets[0], got), sigs[0], `vector "${v.name}": signature`);
    const headers: [string, string][] = (v.headers ?? []).map((h) => [h.name, h.value]);
    if (headers.length > 0) headers.push(["X-Relay-Signed-Headers", v.headers.map((h) => h.name.toLowerCase()).join(",")]);
    headers.push(["X-Relay-Delivery", v.delivery_id]);
    headers.push(["X-Relay-Signature", `t=${v.t},${sigs.map((s) => `v1=${s}`).join(",")}`]);
    try {
      verify(headers, Buffer.from(v.body, "utf8"), secrets, { now: v.t });
    } catch (e) {
      assert.fail(`vector "${v.name}": ${(e as Error).message}`);
    }
  });
}
