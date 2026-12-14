// A small Redis client for the reads the web view sends (HMGET, GET, SCAN): RESP2 over one socket,
// commands pipelined, replies matched in order. No dependencies (ADR 0013). Not a general client:
// no pub/sub, cluster, RESP3 or reconnect; a broken connection stays broken.

import { connect, type Socket } from "node:net";

export type Reply = string | number | Uint8Array | null | Reply[] | RedisError;

export class RedisError extends Error {}
export class ProtocolError extends Error {}

export interface Options {
  host: string;
  port: number;
  username?: string;
  password?: string;
  db: number;
  timeoutMs: number;
}

/** redis://[user[:password]@]host[:port][/db], as FEATURELY_REDIS_URL holds it. */
export function parseURL(raw: string): Options {
  const u = new URL(raw.trim());
  if (u.protocol !== "redis:") throw new Error(`redis url: scheme ${u.protocol}`);
  const opts: Options = { host: u.hostname || "localhost", port: Number(u.port || 6379), db: 0, timeoutMs: 10_000 };
  const user = decodeURIComponent(u.username);
  const pass = decodeURIComponent(u.password);
  if (user && pass) Object.assign(opts, { username: user, password: pass });
  else if (user) opts.password = user; // redis://password@host
  const path = u.pathname.replace(/^\/+|\/+$/g, "");
  if (path) {
    if (!/^\d+$/.test(path)) throw new Error(`redis url: database ${path}`);
    opts.db = Number(path);
  }
  return opts;
}

/** Incremental RESP2 parser: feed bytes, take complete replies. */
export class Parser {
  private buf = new Uint8Array(0);
  private pos = 0;

  feed(chunk: Uint8Array): void {
    const rest = this.buf.subarray(this.pos);
    const next = new Uint8Array(rest.length + chunk.length);
    next.set(rest);
    next.set(chunk, rest.length);
    this.buf = next;
    this.pos = 0;
  }

  /** The next complete reply, or undefined when more bytes are needed. */
  next(): Reply | undefined {
    const start = this.pos;
    const reply = this.read();
    if (reply === undefined) this.pos = start;
    return reply;
  }

  private line(): string | undefined {
    for (let i = this.pos; i + 1 < this.buf.length; i++) {
      if (this.buf[i] === 13 && this.buf[i + 1] === 10) {
        const text = new TextDecoder().decode(this.buf.subarray(this.pos, i));
        this.pos = i + 2;
        return text;
      }
    }
    return undefined;
  }

  private read(): Reply | undefined {
    const line = this.line();
    if (line === undefined) return undefined;
    const kind = line[0];
    const rest = line.slice(1);
    if (kind === "+") return rest;
    if (kind === "-") return new RedisError(rest);
    if (kind === ":") {
      if (!/^-?\d+$/.test(rest)) throw new ProtocolError(`integer ${rest}`);
      return Number(rest);
    }
    if (kind === "$") {
      const n = Number(rest);
      if (!Number.isInteger(n) || n < -1) throw new ProtocolError(`bulk length ${rest}`);
      if (n === -1) return null;
      if (this.buf.length < this.pos + n + 2) return undefined;
      const out = this.buf.slice(this.pos, this.pos + n);
      if (this.buf[this.pos + n] !== 13 || this.buf[this.pos + n + 1] !== 10) throw new ProtocolError("bulk without CRLF");
      this.pos += n + 2;
      return out;
    }
    if (kind === "*") {
      const n = Number(rest);
      if (!Number.isInteger(n) || n < -1) throw new ProtocolError(`array length ${rest}`);
      if (n === -1) return null;
      const items: Reply[] = [];
      for (let i = 0; i < n; i++) {
        const item = this.read();
        if (item === undefined) return undefined;
        items.push(item);
      }
      return items;
    }
    throw new ProtocolError(`reply type ${JSON.stringify(kind)}`);
  }
}

export function encodeCommand(args: string[]): Uint8Array {
  const enc = new TextEncoder();
  const parts: Uint8Array[] = [enc.encode(`*${args.length}\r\n`)];
  for (const a of args) {
    const b = enc.encode(a);
    parts.push(enc.encode(`$${b.length}\r\n`), b, enc.encode("\r\n"));
  }
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

interface Waiting {
  resolve: (r: Reply) => void;
  reject: (e: Error) => void;
}

export class Connection {
  private parser = new Parser();
  private waiting: Waiting[] = [];
  private broken: Error | null = null;
  private readonly socket: Socket;
  private readonly timeoutMs: number;

  constructor(socket: Socket, timeoutMs = 10_000) {
    this.socket = socket;
    this.timeoutMs = timeoutMs;
    socket.on("data", (chunk: Uint8Array) => {
      try {
        this.parser.feed(chunk);
        for (let r = this.parser.next(); r !== undefined; r = this.parser.next()) this.waiting.shift()?.resolve(r);
      } catch (e) {
        this.fail(e as Error);
      }
    });
    socket.on("error", (e) => this.fail(e));
    socket.on("close", () => this.fail(new Error("redis: connection closed")));
  }

  static async open(opts: Options): Promise<Connection> {
    const socket = connect({ host: opts.host, port: opts.port });
    await new Promise<void>((resolve, reject) => {
      socket.once("connect", resolve);
      socket.once("error", reject);
    });
    const c = new Connection(socket, opts.timeoutMs);
    try {
      if (opts.password !== undefined) {
        await c.do(opts.username ? ["AUTH", opts.username, opts.password] : ["AUTH", opts.password]);
      }
      if (opts.db) await c.do(["SELECT", String(opts.db)]);
    } catch (e) {
      socket.destroy();
      throw e;
    }
    return c;
  }

  private fail(e: Error): void {
    if (this.broken) return;
    this.broken = e;
    for (const w of this.waiting.splice(0)) w.reject(e);
    this.socket.destroy();
  }

  /** Replies of commands sent in one write, in order; error replies come back as RedisError values. */
  pipeline(cmds: string[][]): Promise<Reply[]> {
    if (this.broken) return Promise.reject(this.broken);
    const promises = cmds.map(
      () => new Promise<Reply>((resolve, reject) => this.waiting.push({ resolve, reject })),
    );
    const timer = setTimeout(() => this.fail(new Error(`redis: no reply in ${this.timeoutMs} ms`)), this.timeoutMs);
    this.socket.write(Buffer.concat(cmds.map(encodeCommand)));
    return Promise.all(promises).finally(() => clearTimeout(timer));
  }

  /** One command; an error reply is thrown. */
  async do(args: string[]): Promise<Reply> {
    const [reply] = await this.pipeline([args]);
    if (reply instanceof RedisError) throw reply;
    return reply;
  }

  close(): void {
    this.broken ??= new Error("redis: connection closed");
    this.socket.destroy();
  }
}
