// The normalized client cache (ADR 0004).
//
// Entities: any object with a string `type` and an `id` is stored once, under `type:id`; a newer
// copy replaces the cached one, so every view showing it follows a write whose answer carries it.
// Queries: by key; a list is kept as references to entities, a single entity as one reference.
// Local rows: an object a write appended to a list without being an entity is kept in that list
// as `local:<n>` until an entity with the same `type:id` arrives.
import { keyId, type Family, type QueryKey } from "./keys";

type Ref = { __ref: string };
type LocalRef = { __local: string };
type Stored = unknown;

export interface QueryState {
  status: "loading" | "ready" | "error";
  data: unknown;
  error: unknown;
}

interface Query {
  key: QueryKey;
  fetcher: () => Promise<unknown>;
  status: QueryState["status"];
  data: Stored;
  error: unknown;
  local: Map<string, Record<string, unknown>>;
  version: number;
  subscribers: number;
  stale: boolean;
  inflight: Promise<void> | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

class Store {
  private entities = new Map<string, Record<string, unknown>>();
  private queries = new Map<string, Query>();
  private listeners = new Set<() => void>();
  private localCounter = 0;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private emit(): void {
    this.listeners.forEach((listener) => listener());
  }

  private touchAll(): void {
    for (const query of this.queries.values()) query.version++;
  }

  /** Replaces entities by `type:id`, recursively; returns the value with references. */
  normalize(value: unknown): Stored {
    if (Array.isArray(value)) return value.map((item) => this.normalize(item));
    if (!isRecord(value)) return value;
    const fields: Record<string, unknown> = {};
    for (const [name, field] of Object.entries(value)) fields[name] = this.normalize(field);
    if (typeof value.type === "string" && value.id !== undefined && value.id !== null) {
      const entityKey = `${value.type}:${String(value.id)}`;
      this.entities.set(entityKey, fields);
      this.dropLocalRows(entityKey);
      return { __ref: entityKey } satisfies Ref;
    }
    return fields;
  }

  private dropLocalRows(entityKey: string): void {
    for (const query of this.queries.values()) {
      for (const [localKey, row] of query.local) {
        if (`${String(row.type)}:${String(row.id)}` === entityKey) {
          query.local.delete(localKey);
          if (Array.isArray(query.data)) {
            query.data = query.data.filter((item) => !(isRecord(item) && item.__local === localKey));
          }
        }
      }
    }
  }

  private denormalize(value: Stored, query: Query, seen = new Set<string>()): unknown {
    if (Array.isArray(value)) return value.map((item) => this.denormalize(item, query, seen));
    if (!isRecord(value)) return value;
    if (typeof value.__ref === "string") {
      const entity = this.entities.get(value.__ref);
      if (!entity || seen.has(value.__ref)) return entity ?? null;
      return this.denormalize(entity, query, new Set([...seen, value.__ref]));
    }
    if (typeof value.__local === "string") return query.local.get(value.__local) ?? null;
    const out: Record<string, unknown> = {};
    for (const [name, field] of Object.entries(value)) out[name] = this.denormalize(field, query, seen);
    return out;
  }

  /** Takes in a write's answer: its entities replace the cached ones. */
  ingest(value: unknown): void {
    this.normalize(value);
    this.touchAll();
    this.emit();
  }

  /** Adds a write's answer to the end of a list query. */
  append(queryKey: QueryKey, item: unknown): void {
    const query = this.queries.get(keyId(queryKey));
    if (!query || !Array.isArray(query.data)) return;
    const normalized = this.normalize(item);
    if (isRecord(normalized) && typeof normalized.__ref === "string") {
      query.data = [...query.data, normalized];
    } else if (isRecord(item)) {
      const localKey = `local:${++this.localCounter}`;
      query.local.set(localKey, item);
      query.data = [...query.data, { __local: localKey } satisfies LocalRef];
    }
    this.touchAll();
    this.emit();
  }

  version(id: string): number {
    return this.queries.get(id)?.version ?? -1;
  }

  read(id: string): QueryState {
    const query = this.queries.get(id);
    if (!query) return { status: "loading", data: undefined, error: undefined };
    return { status: query.status, data: this.denormalize(query.data, query), error: query.error };
  }

  /** Registers an active query and fetches it when it has no data or is stale. */
  watch(queryKey: QueryKey, fetcher: () => Promise<unknown>): () => void {
    const id = keyId(queryKey);
    let query = this.queries.get(id);
    if (!query) {
      query = {
        key: queryKey, fetcher, status: "loading", data: undefined, error: undefined, local: new Map(),
        version: 0, subscribers: 0, stale: true, inflight: null,
      };
      this.queries.set(id, query);
    }
    query.fetcher = fetcher;
    query.subscribers++;
    if (query.stale) void this.fetch(query);
    return () => {
      query.subscribers--;
    };
  }

  private fetch(query: Query): Promise<void> {
    if (query.inflight) return query.inflight;
    query.stale = false;
    query.inflight = query
      .fetcher()
      .then((value) => {
        const normalized = this.normalize(value);
        const pending = [...query.local.keys()].map((localKey) => ({ __local: localKey }) satisfies LocalRef);
        query.data = Array.isArray(normalized) && pending.length ? [...normalized, ...pending] : normalized;
        query.status = "ready";
        query.error = undefined;
      })
      .catch((error: unknown) => {
        query.status = "error";
        query.error = error;
      })
      .finally(() => {
        query.inflight = null;
        this.touchAll();
        this.emit();
      });
    return query.inflight;
  }

  /** Refetches the active queries of these families in the workspace (and the global ones). */
  invalidate(families: readonly Family[], ws: string | null): Promise<void> {
    const work: Promise<void>[] = [];
    for (const query of this.queries.values()) {
      if (!families.includes(query.key.family)) continue;
      if (query.key.ws !== null && query.key.ws !== ws) continue;
      if (query.subscribers > 0) work.push(this.fetch(query));
      else query.stale = true;
    }
    return Promise.all(work).then(() => undefined);
  }

  /** Forgets everything (sign-out). */
  clear(): void {
    this.entities.clear();
    this.queries.clear();
    this.emit();
  }
}

export const store = new Store();
