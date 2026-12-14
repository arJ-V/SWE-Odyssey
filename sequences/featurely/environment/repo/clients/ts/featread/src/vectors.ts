// Answers the gate's H3-vectors request (JSON on stdin) with this port's encoder and codec, in the
// shape clients/go/featread/vectors answers it (ADR 0013, "Keeping the three in step"):
//
//   node src/vectors.ts < request.json
//
// `bin/featctl validate --rule H3-vectors` runs it.

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { decode, encode, fromHex, toHex, type Value } from "./codec.ts";
import * as keys from "./keys.ts";

type Vector = Record<string, unknown>;

export interface Request {
  vectors?: Record<string, Vector[]>;
  slots?: Record<string, keys.SlotRequest | null>;
  keys?: Record<string, { view: string; version: number; mode: string }>;
  probe_ids?: string[];
  decode?: string[];
}

function guard(compute: () => unknown): unknown {
  try {
    return compute();
  } catch (e) {
    return { error: `${(e as Error).name}: ${(e as Error).message}` };
  }
}

export function decodeOutput(key: string): unknown {
  const d = keys.decodeKey(key);
  return d === null ? null : { kind: d.kind, view: d.view, entity: d.entity, version: d.version };
}

function str(v: Vector, k: string): string {
  if (typeof v[k] !== "string") throw new Error(`vector field ${k} is not a string`);
  return v[k] as string;
}

function vector(kind: string, v: Vector, slots: Request["slots"]): unknown {
  switch (kind) {
    case "online_key":
    case "bucket_key": {
      const build = kind === "online_key" ? keys.onlineKey : keys.bucketKey;
      return build(str(v, "view"), String(v.entity), Number(v.version ?? 1));
    }
    case "decode_key":
      return decodeOutput(str(v, "key"));
    case "slot": {
      const req = slots?.[String(v.ref)];
      return req ? keys.slotOf(req) : null;
    }
    case "codec": {
      const decoded = decode(fromHex(str(v, "hex")));
      return { hex: toHex(encode(v.value as Value, str(v, "dtype"))), decoded: typeof decoded === "bigint" ? String(decoded) : decoded };
    }
  }
  throw new Error(`unknown vector kind ${kind}`);
}

export function compute(req: Request): Record<string, unknown> {
  const vectors: Record<string, unknown[]> = {};
  for (const [kind, list] of Object.entries(req.vectors ?? {})) {
    vectors[kind] = list.map((v) => guard(() => vector(kind, v, req.slots)));
  }
  const slots: Record<string, unknown> = {};
  for (const [ref, sr] of Object.entries(req.slots ?? {})) slots[ref] = guard(() => (sr ? keys.slotOf(sr) : null));
  const built: Record<string, Record<string, string>> = {};
  for (const [ref, kr] of Object.entries(req.keys ?? {})) {
    const make = kr.mode === "streaming" ? keys.bucketKey : keys.onlineKey;
    built[ref] = Object.fromEntries((req.probe_ids ?? []).map((id) => [id, make(kr.view, id, kr.version)]));
  }
  return {
    reader: "ts",
    key_format: keys.KEY_FORMAT,
    vectors,
    slots,
    keys: built,
    decode: (req.decode ?? []).map((k) => guard(() => decodeOutput(k))),
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    process.stdout.write(JSON.stringify(compute(JSON.parse(readFileSync(0, "utf-8")))) + "\n");
  } catch (e) {
    process.stderr.write(`featread vectors: ${(e as Error).message}\n`);
    process.exit(1);
  }
}
