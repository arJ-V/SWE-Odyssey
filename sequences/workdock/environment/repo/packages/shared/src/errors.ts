// House error codes (convention C3). An AppError serializes as {"error": code, ...extra}.
export const ERRORS = {
  unauthenticated: 401,
  forbidden: 403,
  extension_disabled: 403,
  not_found: 404,
  already_archived: 409,
  has_open_tasks: 409,
  rolled_back: 409,
  invalid: 400,
} as const;

export type ErrorCode = keyof typeof ERRORS;

export class AppError extends Error {
  readonly code: string;
  readonly status: number;
  readonly extra: Record<string, unknown>;

  constructor(code: string, status?: number, extra: Record<string, unknown> = {}) {
    super(code);
    this.code = code;
    this.status = status ?? (ERRORS as Record<string, number>)[code] ?? 500;
    this.extra = extra;
  }

  toJSON(): Record<string, unknown> {
    return { error: this.code, ...this.extra };
  }
}
