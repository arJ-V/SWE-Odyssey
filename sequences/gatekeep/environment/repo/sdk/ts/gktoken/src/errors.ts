/**
 * Errors. Every error has the `code` the gateway would use for the same thing where there is one
 * (`token_invalid`), or one of the SDK's own (`caveat_invalid`, `gateway_unreachable`,
 * `bad_response`). A refusal by the gateway carries the gateway's code, status, message and
 * correlation id, which is what gatekeep support asks for. The codes are the Python SDK's.
 */
export class GkTokenError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = new.target.name;
    this.code = code;
  }
}

/** The string is not a gatekeep token (the gateway would answer 401 `token_invalid`). */
export class TokenInvalid extends GkTokenError {
  constructor(message: string) {
    super("token_invalid", message);
  }
}

/** The caveat is malformed: refused before anything is sent. */
export class CaveatInvalid extends GkTokenError {
  constructor(message: string) {
    super("caveat_invalid", message);
  }
}

/**
 * The gateway refused the request, could not be reached, or answered something unexpected.
 * `status` is the HTTP status (undefined when there was no answer).
 */
export class GatewayError extends GkTokenError {
  readonly status?: number;
  readonly correlationId?: string;

  constructor(code: string, message: string, status?: number, correlationId?: string) {
    const where = status === undefined ? "" : ` (HTTP ${status}${correlationId ? `, correlation id ${correlationId}` : ""})`;
    super(code, `${code}: ${message}${where}`);
    this.status = status;
    this.correlationId = correlationId;
  }
}
