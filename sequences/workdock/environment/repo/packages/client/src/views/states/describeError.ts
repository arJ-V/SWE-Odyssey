// What a failed read or write means to the person, in the catalog's words. The API answers with
// the house error codes (packages/shared/src/errors.ts) as ApiError; anything else is the network
// or a bug.
import { ApiError } from "../../api/http";
import { t } from "../../i18n";

export type ErrorKind =
  | "network"
  | "unauthorized"
  | "forbidden"
  | "not_found"
  | "extension_disabled"
  | "conflict"
  | "invalid"
  | "server";

/** The kind of a failure, from its HTTP status and house code. */
export function errorKind(error: unknown): ErrorKind {
  if (!(error instanceof ApiError)) return "network";
  if (error.code === "extension_disabled") return "extension_disabled";
  if (error.status === 401) return "unauthorized";
  if (error.status === 403) return "forbidden";
  if (error.status === 404) return "not_found";
  if (error.status === 409) return "conflict";
  if (error.status === 400 || error.status === 422) return "invalid";
  return "server";
}

/** One sentence for the person: what went wrong and, where there is one, what to do about it. */
export function describeError(error: unknown): string {
  const kind = errorKind(error);
  switch (kind) {
    case "network":
      return t("state.error.network");
    case "unauthorized":
      return t("state.error.unauthorized");
    case "forbidden":
      return t("state.error.forbidden");
    case "not_found":
      return t("state.error.not_found");
    case "extension_disabled":
      return t("state.error.extension_disabled");
    case "conflict":
      return t("state.error.conflict");
    case "invalid":
      return t("state.error.invalid");
    default:
      return t("state.error.server", { code: error instanceof ApiError ? error.status : "?" });
  }
}

/** A short reason for a toast after a write ("forbidden", "already archived"): the house code in
 * words, without the advice describeError gives. */
export function shortReason(error: unknown): string {
  if (!(error instanceof ApiError)) return t("state.error.network");
  return error.code.replace(/_/g, " ");
}

/** Whether trying again could help (the network, a conflict, the server), as opposed to a refusal. */
export function retryable(error: unknown): boolean {
  const kind = errorKind(error);
  return kind === "network" || kind === "conflict" || kind === "server";
}
