/**
 * gktoken: gatekeep tokens for partners' integrations (the TypeScript twin of the Python SDK).
 *
 *     import { inspect, attenuate } from "@gatekeep/gktoken";
 *     const info = inspect(token);
 *     const child = await attenuate(token, { scopes: ["orders:read"], label: "nightly-report" });
 *
 * See sdk/README.md.
 */
export { CaveatInvalid, GatewayError, GkTokenError, TokenInvalid } from "./errors";
export { API_KEY_PREFIX, PREFIX, asPlain, expired, inspect, isToken, type TokenInfo } from "./token";
export { FIELDS, LABEL_MAX, caveatOf, checkLabel, checkPrefix, toRequest, type Caveat, type ChildRequest } from "./caveat";
export { CHILD_PATH, Client, DEFAULT_GATEWAY, attenuate, getDefaultClient, type ClientOptions } from "./client";
export { checkVectors, same, type VectorFiles } from "./vectors";

export const VERSION = "0.3.0";
