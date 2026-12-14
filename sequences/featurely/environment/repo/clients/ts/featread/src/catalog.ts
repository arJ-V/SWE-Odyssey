// The versions a reader reads: documents of `bin/featctl registry show REF --json` (a version's
// registry entry and its lock entry), which the web view's build ships (ADR 0013).

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import type { Slot, SlotRequest } from "./keys.ts";

interface LockRecord {
  sha256: string;
  slot: Slot | null;
}

export interface LockEntry extends LockRecord {
  published_at?: string;
  amendments?: (LockRecord & { reason?: string; at?: string })[];
}

export interface Doc {
  ref: string;
  feature: { entity?: string; view?: string; owner?: string; description?: string };
  version: {
    status?: string;
    dtype?: string;
    mode?: string;
    window?: string;
    online?: boolean;
    missing_value_policy?: string;
    stream?: { inputs?: string[]; aggregation?: string };
  };
  lock: LockEntry | null;
}

export interface Version {
  ref: string;
  name: string;
  number: number;
  entity: string;
  view: string;
  mode: "batch" | "streaming";
  dtype: string;
  window: string;
  policy: string;
  online: boolean;
  inputs: string[];
  aggregation: string;
  locked: boolean;
  slot: Slot | null; // the latest lock record's
}

/** The authoritative record of a lock entry: its last amendment, else the published record. */
export function latest(entry: LockEntry): LockRecord {
  const amendments = entry.amendments ?? [];
  return amendments.length ? amendments[amendments.length - 1] : entry;
}

export function parseRef(ref: string): [string, number] {
  const m = /^(.+)@([1-9][0-9]*)$/.exec(ref);
  if (!m) throw new Error(`${JSON.stringify(ref)} is not a pinned ref <name>@<k>`);
  return [m[1], Number(m[2])];
}

export function fromDoc(d: Doc): Version {
  const [name, number] = parseRef(d.ref ?? "");
  const view = d.feature?.view;
  if (!view) throw new Error(`${d.ref}: no view`);
  const mode = d.version?.mode;
  if (mode !== "batch" && mode !== "streaming") throw new Error(`${d.ref}: mode ${JSON.stringify(mode)}`);
  const inputs = d.version.stream?.inputs ?? [];
  if (mode === "streaming" && inputs.length === 0) throw new Error(`${d.ref}: a streaming version without inputs`);
  return {
    ref: d.ref, name, number, view, mode,
    entity: d.feature.entity ?? "",
    dtype: d.version.dtype ?? "",
    window: d.version.window ?? "",
    policy: d.version.missing_value_policy ?? "",
    online: d.version.online === true,
    inputs: [...inputs],
    aggregation: d.version.stream?.aggregation ?? "",
    locked: d.lock !== null && d.lock !== undefined,
    slot: d.lock ? latest(d.lock).slot : null,
  };
}

export function served(v: Version): boolean {
  return v.locked && v.online && v.slot !== null;
}

export function slotRequest(v: Version): SlotRequest {
  return { name: v.name, version: v.number, view: v.view, mode: v.mode, online: v.online, inputs: v.inputs };
}

/** A window in whole UTC days ("7d" is today and the six days before it), or an error. */
export function windowDays(v: Version): number {
  const m = /^([1-9][0-9]*)d$/.exec(v.window.trim());
  if (!m) throw new Error(`${v.ref}: window ${JSON.stringify(v.window)} is not whole days`);
  return Number(m[1]);
}

export class Catalog {
  readonly versions: Map<string, Version>;

  constructor(versions: Version[]) {
    this.versions = new Map();
    for (const v of versions) {
      if (this.versions.has(v.ref)) throw new Error(`${v.ref} is described twice`);
      this.versions.set(v.ref, v);
    }
  }

  static fromDocs(docs: Doc[]): Catalog {
    return new Catalog(docs.map(fromDoc));
  }

  /** Files holding one document or an array of them, and directories of *.json files. */
  static load(...paths: string[]): Catalog {
    const docs: Doc[] = [];
    for (const path of paths) {
      const files = statSync(path).isDirectory()
        ? readdirSync(path).filter((f) => f.endsWith(".json")).sort().map((f) => join(path, f))
        : [path];
      for (const file of files) {
        const parsed = JSON.parse(readFileSync(file, "utf-8"));
        docs.push(...(Array.isArray(parsed) ? parsed : [parsed]));
      }
    }
    return Catalog.fromDocs(docs);
  }

  version(ref: string): Version {
    const v = this.versions.get(ref);
    if (!v) throw new Error(`${ref} is not in the catalog (ship its \`featctl registry show --json\`)`);
    return v;
  }

  refs(): string[] {
    return [...this.versions.keys()].sort();
  }
}
