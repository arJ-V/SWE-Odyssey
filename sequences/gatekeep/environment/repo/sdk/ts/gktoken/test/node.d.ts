// The two Node globals the tests use. The SDK has no dependencies, not even @types/node; its own
// sources use only what Node 20 and browsers share (fetch, TextDecoder, AbortController).
declare function require(id: string): any;
declare const process: { argv: string[]; env: Record<string, string | undefined>; exitCode?: number };
declare const __dirname: string;
