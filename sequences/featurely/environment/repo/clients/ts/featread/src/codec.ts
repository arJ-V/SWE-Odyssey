// The TypeScript port of the value codec, featurely/online/codec.py (ADR 0003): one tag byte, then
// the payload. I int64 BE, F float64 BE, M money (int64 minor units), B bool, S UTF-8, N missing.
// Integers come back as numbers when they are safe integers, as bigint beyond that.

export type Value = number | bigint | boolean | string | null;

const TAGS: Record<string, number> = { int: 0x49, float64: 0x46, money: 0x4d, bool: 0x42, string: 0x53 };
const MISSING = 0x4e;

export class CodecError extends Error {}

export function tagFor(dtype: string): string | null {
  return dtype in TAGS ? String.fromCharCode(TAGS[dtype]) : null;
}

function int64(n: number | bigint): bigint {
  return typeof n === "bigint" ? n : BigInt(Math.trunc(n));
}

export function encode(value: Value, dtype: string): Uint8Array {
  if (value === null) return Uint8Array.of(MISSING);
  const tag = TAGS[dtype];
  if (tag === undefined) throw new CodecError(`unknown dtype ${JSON.stringify(dtype)}`);
  if (dtype === "int" || dtype === "money") {
    const out = new Uint8Array(9);
    out[0] = tag;
    new DataView(out.buffer).setBigInt64(1, int64(typeof value === "boolean" ? Number(value) : (value as number | bigint)));
    return out;
  }
  if (dtype === "float64") {
    const out = new Uint8Array(9);
    out[0] = tag;
    new DataView(out.buffer).setFloat64(1, Number(value));
    return out;
  }
  if (dtype === "bool") return Uint8Array.of(tag, value ? 1 : 0);
  const text = new TextEncoder().encode(String(value));
  const out = new Uint8Array(text.length + 1);
  out[0] = tag;
  out.set(text, 1);
  return out;
}

/** The value of a stored field; null for an absent field (raw null) or N. */
export function decode(raw: Uint8Array | null): Value {
  if (raw === null || (raw.length === 1 && raw[0] === MISSING)) return null;
  if (raw.length === 0) throw new CodecError("not a codec value: empty");
  const tag = raw[0];
  const view = new DataView(raw.buffer, raw.byteOffset + 1, raw.length - 1);
  if (tag === TAGS.int || tag === TAGS.money) {
    if (raw.length !== 9) throw new CodecError(`not a codec value: ${String.fromCharCode(tag)} with ${raw.length - 1} bytes`);
    const n = view.getBigInt64(0);
    return n >= BigInt(Number.MIN_SAFE_INTEGER) && n <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(n) : n;
  }
  if (tag === TAGS.float64) {
    if (raw.length !== 9) throw new CodecError(`not a codec value: F with ${raw.length - 1} bytes`);
    return view.getFloat64(0);
  }
  if (tag === TAGS.bool) return raw.length === 2 && raw[1] === 1;
  if (tag === TAGS.string) return new TextDecoder("utf-8").decode(raw.subarray(1));
  throw new CodecError(`not a codec value: tag 0x${tag.toString(16)}`);
}

/** A streaming counter (HINCRBY): a plain decimal integer. */
export function parseCounter(raw: Uint8Array): number {
  const text = new TextDecoder().decode(raw);
  if (!/^-?\d+$/.test(text)) throw new CodecError(`not a counter: ${JSON.stringify(text)}`);
  return Number(text);
}

export function toHex(b: Uint8Array): string {
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

export function fromHex(text: string): Uint8Array {
  if (text.length % 2 !== 0 || /[^0-9a-f]/i.test(text)) throw new CodecError(`not hex: ${text}`);
  const out = new Uint8Array(text.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(text.slice(2 * i, 2 * i + 2), 16);
  return out;
}
