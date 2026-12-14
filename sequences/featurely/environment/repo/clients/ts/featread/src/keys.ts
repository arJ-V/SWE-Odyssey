// The TypeScript port of the store's key encoder, featurely/online/keys.py (ADR 0003, ADR 0013).
//
// keys.py is the layout; this file builds and reads the same keys, byte for byte, for the board's
// web view, which reads zone counters straight from the online store. `featctl validate`
// (H3-vectors) checks it against registry/key_vectors.yaml and against keys.py for every online
// version and probe id. A change to keys.py that changes a key, a field or what decode_key reads
// changes this file in the same commit (and clients/go/featread/keys).
//
//   fl:<view>:<entity_id>       hash   <feature> -> codec value; _ts -> codec I, the cutoff (epoch ms)
//                                      of the run that last wrote this hash
//   fl:st:<view>:<entity_id>    hash   <feature>|<yyyymmdd>|<input> -> plain integer (HINCRBY)
//   fl:_sys:<name>:...          the store's bookkeeping (cursor, applied, built, key_format)
//
// One hash per entity and view. Entity ids are opaque strings, used as they are, never escaped;
// decodeKey takes everything after the view as the id.

export const KEY_FORMAT = 1;
export const PREFIX = "fl";
export const STREAMING = "st";
export const SYSTEM = "_sys";
export const FIELD_SEPARATOR = "|";
const CUTOFF_FIELD = "_ts";

export type Kind = "values" | "counters" | "system";

export interface Decoded {
  kind: Kind;
  view: string | null;
  entity: string | null;
  version: number | null;
  parts: string[];
}

/** The hash holding an entity's values in a view; the version is reserved for versioned views. */
export function onlineKey(view: string, entity: string, version = 1): string {
  return `${PREFIX}:${view}:${entity}`;
}

/** The hash holding an entity's streaming counters in a view. */
export function bucketKey(view: string, entity: string, version = 1): string {
  return `${PREFIX}:${STREAMING}:${view}:${entity}`;
}

/** A key of the store's own bookkeeping: stateKey("cursor", "orders") is fl:_sys:cursor:orders. */
export function stateKey(name: string, ...parts: string[]): string {
  return [PREFIX, SYSTEM, name, ...parts].join(":");
}

export function valueField(feature: string): string {
  return feature;
}

/** The field holding the cutoff of the run a value came from: one per hash. */
export function cutoffField(feature: string): string {
  return CUTOFF_FIELD;
}

export function counterField(feature: string, day: string, input: string): string {
  return [feature, day, input].join(FIELD_SEPARATOR);
}

/** [feature, yyyymmdd, input] of a counter field; null for any other field. */
export function parseCounterField(field: string): [string, string, string] | null {
  const parts = field.split(FIELD_SEPARATOR);
  return parts.length === 3 ? [parts[0], parts[1], parts[2]] : null;
}

/** What a key of the store is; null for a key that is not one of the store's (keys.py, decode_key). */
export function decodeKey(key: string): Decoded | null {
  const parts = key.split(":");
  if (parts.length < 2 || parts[0] !== PREFIX) return null;
  if (parts[1] === SYSTEM) {
    return { kind: "system", view: null, entity: null, version: null, parts: parts.slice(2) };
  }
  if (parts[1] === STREAMING) {
    if (parts.length < 4) return null;
    return { kind: "counters", view: parts[2], entity: parts.slice(3).join(":"), version: 1, parts: [] };
  }
  if (parts.length < 3) return null;
  return { kind: "values", view: parts[1], entity: parts.slice(2).join(":"), version: 1, parts: [] };
}

/** The key the encoder builds for a decoded values or counters key, or null. */
export function build(d: Decoded): string | null {
  if (d.view === null || d.entity === null) return null;
  if (d.kind === "values") return onlineKey(d.view, d.entity, d.version ?? 1);
  if (d.kind === "counters") return bucketKey(d.view, d.entity, d.version ?? 1);
  return null;
}

/** SCAN MATCH patterns of every key of a view (values and counters). */
export function viewPatterns(view: string): string[] {
  return [`${PREFIX}:${view}:*`, `${PREFIX}:${STREAMING}:${view}:*`];
}

export function storePattern(): string {
  return `${PREFIX}:*`;
}

const GLOB_SPECIAL = new Set(["\\", "*", "?", "[", "]"]);

/** text as a literal inside a Redis glob pattern: a backslash before each of \ * ? [ ]. */
export function globEscape(text: string): string {
  let out = "";
  for (const ch of text) out += GLOB_SPECIAL.has(ch) ? "\\" + ch : ch;
  return out;
}

/** SCAN MATCH patterns that find every key of a view holding the id (and maybe more). */
export function entityPatterns(view: string, entity: string): string[] {
  return viewPatterns(view).map((p) => (p.endsWith("*") ? p + globEscape(entity) + "*" : p));
}

// --- slots (ADR 0001) -------------------------------------------------------------------------

/** [key, field], templates over {entity}, {day} and {input}. */
export type Template = [string, string];
/** A version's slot by part: value and cutoff (batch), counters (streaming). */
export type Slot = Record<string, Template>;

export interface SlotRequest {
  name: string;
  version: number;
  view: string;
  mode: string;
  online: boolean;
  inputs?: string[];
}

/** keys.py's slot(): where a version lives, built by calling the builders with the placeholders. */
export function slotOf(req: SlotRequest): Slot | null {
  if (!req.online) return null;
  if (req.mode === "streaming") {
    return { counters: [bucketKey(req.view, "{entity}", req.version), counterField(req.name, "{day}", "{input}")] };
  }
  const key = onlineKey(req.view, "{entity}", req.version);
  return { value: [key, valueField(req.name)], cutoff: [key, cutoffField(req.name)] };
}

/** The template with its placeholders bound in one pass (an id holding "{day}" stays as it is). */
export function fill(t: Template, entity: string, day = "", input = ""): Template {
  const bind = (s: string) =>
    s.replace(/\{entity\}|\{day\}|\{input\}/g, (hole) => (hole === "{entity}" ? entity : hole === "{day}" ? day : input));
  return [bind(t[0]), bind(t[1])];
}

export function sameSlot(a: Slot | null, b: Slot | null): boolean {
  if (a === null || b === null) return a === b;
  const pa = Object.keys(a).sort();
  const pb = Object.keys(b).sort();
  if (pa.join() !== pb.join()) return false;
  return pa.every((p) => a[p][0] === b[p][0] && a[p][1] === b[p][1]);
}

export function slotText(s: Slot | null): string {
  if (s === null) return "none";
  return Object.keys(s).sort().map((p) => `${p} ${s[p][0]} ${s[p][1]}`).join("; ");
}
