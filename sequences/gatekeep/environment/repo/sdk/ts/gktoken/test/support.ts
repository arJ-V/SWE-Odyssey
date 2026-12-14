const fs = require("fs");
const path = require("path");

/** sdk/vectors (from build/test/ after compilation), or GK_SDK_VECTORS. */
export const VECTORS: string = process.env.GK_SDK_VECTORS || path.resolve(__dirname, "..", "..", "..", "..", "vectors");

export function readVector(file: string): any {
  return JSON.parse(fs.readFileSync(path.join(VECTORS, file), "utf8"));
}

export function token(name: string): string {
  const t = readVector("roots.json").tokens.find((x: any) => x.name === name);
  if (!t) throw new Error(`no token vector ${name}`);
  return t.token;
}

export interface Seen {
  url: string;
  init: RequestInit;
}

/** A fetch that records what it is sent and answers `status` with `body`. */
export function fakeFetch(status: number, body: string, seen: Seen[]): typeof fetch {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    seen.push({ url: String(input), init: init ?? {} });
    return new Response(body, { status, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
}

export function houseError(code: string, message = "", correlationId = "c-1"): string {
  return JSON.stringify({ error: { code, message, correlation_id: correlationId } });
}
