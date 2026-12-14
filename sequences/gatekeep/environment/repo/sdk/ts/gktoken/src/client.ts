/**
 * The gateway's child endpoint, `POST /v1/tokens/child` (ADR 0002, "Children"): the parent token
 * is the bearer, the body is the caveat as a full request, the answer `{"token": "..."}`. Errors
 * come back in the house shape (ADR 0006), `{"error": {"code", "message", "correlation_id"}}`, and
 * are thrown as `GatewayError` with that code. Uses the global `fetch` (Node 20, browsers).
 */
import { toRequest, type Caveat } from "./caveat";
import { GatewayError } from "./errors";
import { inspect } from "./token";

export const DEFAULT_GATEWAY = "http://127.0.0.1:8080";
export const CHILD_PATH = "/v1/tokens/child";
export const USER_AGENT = "gktoken-ts/0.3.0";

function environmentGateway(): string | undefined {
  const env = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env;
  return env?.GK_GATEWAY || undefined;
}

export interface ClientOptions {
  /** Milliseconds per request (default 10 000). */
  timeoutMs?: number;
  /** For tests and unusual runtimes; the global fetch by default. */
  fetch?: typeof fetch;
}

export class Client {
  readonly gateway: string;
  private readonly timeoutMs: number;
  private readonly fetchImpl: typeof fetch;

  constructor(gateway?: string, options: ClientOptions = {}) {
    this.gateway = (gateway || environmentGateway() || DEFAULT_GATEWAY).replace(/\/+$/, "");
    this.timeoutMs = options.timeoutMs ?? 10_000;
    this.fetchImpl = options.fetch ?? ((input, init) => fetch(input, init));
  }

  /** A child of `token` narrowed by `caveat`, exactly as the gateway minted it. */
  async attenuate(token: string, caveat: Caveat): Promise<string> {
    const parent = inspect(token);
    const body = toRequest(caveat, parent);
    const answer = await this.post(CHILD_PATH, token.trim(), body);
    const child = answer["token"];
    if (typeof child !== "string" || child === "") throw new GatewayError("bad_response", "the gateway's answer has no token", 200);
    return child;
  }

  private async post(path: string, bearer: string, body: unknown): Promise<Record<string, unknown>> {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), this.timeoutMs);
    let response: Response;
    let text: string;
    try {
      response = await this.fetchImpl(this.gateway + path, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${bearer}`,
          "Content-Type": "application/json",
          Accept: "application/json",
          "User-Agent": USER_AGENT,
        },
        body: JSON.stringify(body),
        signal: abort.signal,
      });
      text = await response.text();
    } catch (e) {
      throw new GatewayError("gateway_unreachable", `${this.gateway}: ${(e as Error).message}`);
    } finally {
      clearTimeout(timer);
    }
    if (!response.ok) throw refusal(response.status, text);
    let answer: unknown;
    try {
      answer = JSON.parse(text);
    } catch {
      throw new GatewayError("bad_response", "the gateway's answer is not JSON", response.status);
    }
    if (answer === null || typeof answer !== "object" || Array.isArray(answer)) {
      throw new GatewayError("bad_response", "the gateway's answer is not a JSON object", response.status);
    }
    return answer as Record<string, unknown>;
  }
}

function refusal(status: number, text: string): GatewayError {
  try {
    const error = (JSON.parse(text) as { error?: { code?: unknown; message?: unknown; correlation_id?: unknown } }).error;
    if (error && typeof error.code === "string") {
      const correlation = typeof error.correlation_id === "string" ? error.correlation_id : undefined;
      return new GatewayError(error.code, String(error.message ?? ""), status, correlation);
    }
  } catch {
    // not JSON: below
  }
  return new GatewayError("bad_response", `HTTP ${status} without a gatekeep error`, status);
}

let defaultClient: Client | undefined;

/** The client `attenuate` uses: `GK_GATEWAY`, else the workstation's gateway. */
export function getDefaultClient(): Client {
  const want = (environmentGateway() || DEFAULT_GATEWAY).replace(/\/+$/, "");
  if (!defaultClient || defaultClient.gateway !== want) defaultClient = new Client(want);
  return defaultClient;
}

/** A child of `token` narrowed by `caveat` (any of scopes, expires_in, prefix, label). */
export function attenuate(token: string, caveat: Caveat, client?: Client): Promise<string> {
  return (client ?? getDefaultClient()).attenuate(token, caveat);
}
