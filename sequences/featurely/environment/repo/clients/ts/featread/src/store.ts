// What the reader needs of the online store, in Redis (RedisStore) or in memory (MapStore).

import { Connection, RedisError, parseURL, type Reply } from "./resp.ts";

export interface HashRead {
  key: string;
  fields: string[];
}

export interface Store {
  /** Fields of hashes in one round trip; null for an absent field or key. */
  hmget(reads: HashRead[]): Promise<(Uint8Array | null)[][]>;
  get(key: string): Promise<Uint8Array | null>;
  /** Every key matching a glob pattern (SCAN MATCH, never KEYS); a key may come more than once. */
  scan(match: string, each: (key: string) => void): Promise<void>;
  close(): void;
}

export const SCAN_COUNT = 1000;

function bulks(r: Reply): (Uint8Array | null)[] {
  if (r instanceof RedisError) throw r;
  if (!Array.isArray(r)) throw new Error("redis: want an array reply");
  return r.map((x) => {
    if (x !== null && !(x instanceof Uint8Array)) throw new Error("redis: want bulk strings");
    return x;
  });
}

const text = (b: Uint8Array) => new TextDecoder().decode(b);

export class RedisStore implements Store {
  private readonly conn: Connection;

  constructor(conn: Connection) {
    this.conn = conn;
  }

  static async open(url: string): Promise<RedisStore> {
    return new RedisStore(await Connection.open(parseURL(url)));
  }

  async hmget(reads: HashRead[]): Promise<(Uint8Array | null)[][]> {
    if (reads.length === 0) return [];
    const replies = await this.conn.pipeline(reads.map((r) => ["HMGET", r.key, ...r.fields]));
    return replies.map(bulks);
  }

  async get(key: string): Promise<Uint8Array | null> {
    const r = await this.conn.do(["GET", key]);
    if (r !== null && !(r instanceof Uint8Array)) throw new Error("redis: GET reply");
    return r;
  }

  async scan(match: string, each: (key: string) => void): Promise<void> {
    let cursor = "0";
    do {
      const r = await this.conn.do(["SCAN", cursor, "MATCH", match, "COUNT", String(SCAN_COUNT)]);
      if (!Array.isArray(r) || r.length !== 2 || !(r[0] instanceof Uint8Array)) throw new Error("redis: SCAN reply");
      cursor = text(r[0]);
      for (const k of bulks(r[1])) if (k) each(text(k));
    } while (cursor !== "0");
  }

  close(): void {
    this.conn.close();
  }
}

export class MapStore implements Store {
  readonly hashes = new Map<string, Map<string, Uint8Array>>();
  readonly strings = new Map<string, Uint8Array>();

  hset(key: string, field: string, value: Uint8Array | string): void {
    if (!this.hashes.has(key)) this.hashes.set(key, new Map());
    this.hashes.get(key)!.set(field, typeof value === "string" ? new TextEncoder().encode(value) : value);
  }

  set(key: string, value: string): void {
    this.strings.set(key, new TextEncoder().encode(value));
  }

  async hmget(reads: HashRead[]): Promise<(Uint8Array | null)[][]> {
    return reads.map((r) => r.fields.map((f) => this.hashes.get(r.key)?.get(f) ?? null));
  }

  async get(key: string): Promise<Uint8Array | null> {
    return this.strings.get(key) ?? null;
  }

  async scan(match: string, each: (key: string) => void): Promise<void> {
    for (const k of [...this.hashes.keys(), ...this.strings.keys()].sort()) if (globMatch(match, k)) each(k);
  }

  close(): void {}
}

/** A key against a Redis glob pattern, as SCAN MATCH reads it: * ? [abc] [^a-z] and \ escapes. */
export function globMatch(pattern: string, key: string): boolean {
  let p = 0;
  let s = 0;
  while (p < pattern.length) {
    const c = pattern[p];
    if (c === "*") {
      while (pattern[p + 1] === "*") p++;
      if (p + 1 === pattern.length) return true;
      for (let i = s; i <= key.length; i++) if (globMatch(pattern.slice(p + 1), key.slice(i))) return true;
      return false;
    }
    if (s >= key.length) return false;
    if (c === "?") {
      p++;
      s++;
      continue;
    }
    if (c === "[") {
      let q = p + 1;
      const not = pattern[q] === "^";
      if (not) q++;
      let hit = false;
      while (q < pattern.length && pattern[q] !== "]") {
        if (pattern[q] === "\\" && q + 1 < pattern.length) {
          q++;
          if (pattern[q] === key[s]) hit = true;
        } else if (q + 2 < pattern.length && pattern[q + 1] === "-" && pattern[q + 2] !== "]") {
          const [lo, hi] = [pattern[q], pattern[q + 2]].sort();
          if (key[s] >= lo && key[s] <= hi) hit = true;
          q += 2;
        } else if (pattern[q] === key[s]) {
          hit = true;
        }
        q++;
      }
      if (hit === not) return false;
      p = q < pattern.length ? q + 1 : q;
      s++;
      continue;
    }
    const literal = c === "\\" && p + 1 < pattern.length ? pattern[++p] : c;
    if (literal !== key[s]) return false;
    p++;
    s++;
  }
  return s === key.length;
}
