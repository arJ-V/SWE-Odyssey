// Reads feature values at the slots the lock records (ADR 0001), decoded with the store's codec
// (ADR 0003), the way clients/go/featread does (ADR 0013): no filling (ADR 0004 is
// featurely/policy.py's), no judgement of whether a value is current, no writes.

import { Catalog, served, slotRequest, windowDays, type Version } from "./catalog.ts";
import { decode, parseCounter, type Value } from "./codec.ts";
import * as keys from "./keys.ts";
import type { HashRead, Store } from "./store.ts";

export interface Result {
  ref: string;
  value: Value; // null when nothing is stored
  present: boolean;
  policy: string; // missing_value_policy, for the caller's own rule
  cutoff: Date | null; // batch: the cutoff of the run the value came from
  days: string[]; // streaming: the UTC days summed, oldest first
}

export type Rows = Record<string, Record<string, Result>>;

/** Streaming aggregations this reader knows; any other is refused, never guessed. */
export const AGGREGATIONS: Record<string, (totals: Map<string, number>, inputs: string[]) => number> = {
  sum: (totals, inputs) => inputs.reduce((n, input) => n + (totals.get(input) ?? 0), 0),
};

export class SlotMismatchError extends Error {}
export class UnsupportedError extends Error {}
export class KeyFormatError extends Error {}

/** The house clock: FEATURELY_NOW when set, else the system clock. */
export function houseNow(): Date {
  const pinned = process.env.FEATURELY_NOW?.trim();
  if (!pinned) return new Date();
  if (!/(Z|[+-]\d\d:?\d\d)$/.test(pinned)) throw new Error(`FEATURELY_NOW=${pinned} has no zone`);
  const t = new Date(pinned);
  if (Number.isNaN(t.getTime())) throw new Error(`FEATURELY_NOW=${pinned} is not an instant`);
  return t;
}

/** The yyyymmdd UTC days of a window of n whole days ending on now's day, oldest first. */
export function utcDays(now: Date, n: number): string[] {
  const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const out: string[] = [];
  for (let i = n - 1; i >= 0; i--) out.push(new Date(today - i * 86_400_000).toISOString().slice(0, 10).replaceAll("-", ""));
  return out;
}

export class Reader {
  readonly store: Store;
  readonly catalog: Catalog;
  private readonly now: () => Date;

  /** Refuses a catalog whose locked slots this port's encoder does not build, or whose streaming
   * versions it cannot aggregate. */
  constructor(store: Store, catalog: Catalog, now: () => Date = houseNow) {
    this.store = store;
    this.catalog = catalog;
    this.now = now;
    const mismatches: string[] = [];
    const unsupported: string[] = [];
    for (const ref of catalog.refs()) {
      const v = catalog.version(ref);
      if (!served(v)) continue;
      const built = keys.slotOf(slotRequest(v));
      if (!keys.sameSlot(built, v.slot)) {
        mismatches.push(`${ref}: lock ${keys.slotText(v.slot)}; encoder ${keys.slotText(built)}`);
      }
      if (v.mode === "streaming") {
        if (!(v.aggregation in AGGREGATIONS)) unsupported.push(`${ref}: aggregation ${JSON.stringify(v.aggregation)}`);
        try {
          windowDays(v);
        } catch (e) {
          unsupported.push((e as Error).message);
        }
      }
    }
    if (mismatches.length) {
      throw new SlotMismatchError(
        "featread's encoder and the lock disagree (update featread to the release the catalog came from):\n  " +
          mismatches.join("\n  "),
      );
    }
    if (unsupported.length) throw new UnsupportedError(`not supported by this reader: ${unsupported.join("; ")}`);
  }

  async checkKeyFormat(): Promise<void> {
    const raw = await this.store.get(keys.stateKey("key_format"));
    if (raw === null) return;
    const stored = new TextDecoder().decode(raw).trim();
    if (stored !== String(keys.KEY_FORMAT)) {
      throw new KeyFormatError(`the store's keys are format ${stored}, featread's are ${keys.KEY_FORMAT}`);
    }
  }

  async get(ids: string[], refs: string[]): Promise<Rows> {
    const versions = refs.map((ref) => {
      const v = this.catalog.version(ref);
      if (!served(v)) throw new Error(`${ref}: not served online`);
      return v;
    });
    const out: Rows = Object.fromEntries(ids.map((id) => [id, {}]));
    await this.readBatch(ids, versions.filter((v) => v.mode === "batch"), out);
    await this.readStreaming(ids, versions.filter((v) => v.mode === "streaming"), out);
    return out;
  }

  private async readBatch(ids: string[], versions: Version[], out: Rows): Promise<void> {
    if (!versions.length || !ids.length) return;
    const reads: HashRead[] = [];
    const index = new Map<string, number>();
    const at = (key: string, field: string): [number, number] => {
      let i = index.get(key);
      if (i === undefined) {
        i = reads.push({ key, fields: [] }) - 1;
        index.set(key, i);
      }
      let j = reads[i].fields.indexOf(field);
      if (j < 0) j = reads[i].fields.push(field) - 1;
      return [i, j];
    };
    const spots = ids.flatMap((id) =>
      versions.map((v) => {
        const value = at(...keys.fill(v.slot!.value, id));
        const cutoff = at(...keys.fill(v.slot!.cutoff, id));
        return { id, v, value, cutoff };
      }),
    );
    const got = await this.store.hmget(reads);
    for (const { id, v, value, cutoff } of spots) {
      const decoded = decode(got[value[0]][value[1]]);
      const cut = decode(got[cutoff[0]][cutoff[1]]);
      out[id][v.ref] = {
        ref: v.ref, value: decoded, present: decoded !== null, policy: v.policy,
        cutoff: typeof cut === "number" ? new Date(cut) : null, days: [],
      };
    }
  }

  private async readStreaming(ids: string[], versions: Version[], out: Rows): Promise<void> {
    if (!versions.length || !ids.length) return;
    const now = this.now();
    const reads: HashRead[] = [];
    const plans: { id: string; v: Version; days: string[]; inputs: string[] }[] = [];
    for (const v of versions) {
      const days = utcDays(now, windowDays(v));
      for (const id of ids) {
        const fields: string[] = [];
        const inputs: string[] = [];
        let key = "";
        for (const day of days) {
          for (const input of v.inputs) {
            const [k, f] = keys.fill(v.slot!.counters, id, day, input);
            key = k;
            fields.push(f);
            inputs.push(input);
          }
        }
        reads.push({ key, fields });
        plans.push({ id, v, days, inputs });
      }
    }
    const got = await this.store.hmget(reads);
    got.forEach((row, i) => {
      const { id, v, days, inputs } = plans[i];
      const totals = new Map<string, number>();
      let present = false;
      row.forEach((raw, j) => {
        if (raw === null) return;
        totals.set(inputs[j], (totals.get(inputs[j]) ?? 0) + parseCounter(raw));
        present = true;
      });
      out[id][v.ref] = {
        ref: v.ref, value: AGGREGATIONS[v.aggregation](totals, v.inputs), present, policy: v.policy, cutoff: null, days,
      };
    });
  }

  /** Ids with keys in a view, sorted (the SDK's entities()). */
  async entities(view: string): Promise<string[]> {
    const found = new Set<string>();
    for (const pattern of keys.viewPatterns(view)) {
      await this.store.scan(pattern, (key) => {
        const d = keys.decodeKey(key);
        if (d && d.view === view && d.entity) found.add(d.entity);
      });
    }
    return [...found].sort();
  }
}
