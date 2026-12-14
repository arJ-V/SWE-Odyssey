// API tokens (docs/adr/0009-api-tokens.md) as the API answers them, and the rule for their scopes.
// A token is a person's bearer credential in one workspace; the API never answers with the bearer
// except once, when the token is made (`TokenCreatedSchema`).
import { Type, type Static } from "@sinclair/typebox";
import { can, PERMISSIONS, type Permission } from "../permissions.js";
import type { Role } from "../roles.js";
import { Nullable, Timestamp, Uuid } from "./common.js";

/** A permission name as a token scope. */
export const TokenScope = Type.String({ pattern: "^[a-z]+\\.[a-z]+$" });

/** An API token: never the bearer, only its first twelve characters (`prefix`). */
export const ApiTokenSchema = Type.Object({
  type: Type.Literal("api_token"),
  id: Uuid,
  name: Type.String(),
  prefix: Type.String(),
  scopes: Type.Array(TokenScope),
  userId: Uuid,
  ownerName: Type.String(),
  createdAt: Timestamp,
  expiresAt: Nullable(Timestamp),
  lastUsedAt: Nullable(Timestamp),
  revokedAt: Nullable(Timestamp),
});

export const TokenCreateBody = Type.Object(
  {
    name: Type.String({ minLength: 1, maxLength: 80 }),
    scopes: Type.Array(TokenScope, { minItems: 1, maxItems: 32 }),
    /** Days until the token expires; absent or null: it does not expire. */
    expiresInDays: Type.Optional(Nullable(Type.Integer({ minimum: 1, maximum: 366 }))),
  },
  { additionalProperties: false },
);

/** The answer to making a token: the token, and its bearer, which is never shown again. */
export const TokenCreatedSchema = Type.Object({
  token: ApiTokenSchema,
  secret: Type.String({ pattern: "^wdp_[A-Za-z0-9_-]{40}$" }),
});

export const TokenListQuery = Type.Object({
  /** `mine` (the default): the caller's own tokens. `all`: everyone's (permission tokens.manage). */
  owner: Type.Optional(Type.Union([Type.Literal("mine"), Type.Literal("all")])),
  /** Revoked and expired tokens as well. */
  inactive: Type.Optional(Type.Boolean()),
});

export const AccessAuth = Type.Union([Type.Literal("session"), Type.Literal("token")]);

/** One line of the access log: a request made with a token, or to a command or an extension route. */
export const AccessEntrySchema = Type.Object({
  type: Type.Literal("access_entry"),
  id: Type.String(),
  at: Timestamp,
  userId: Uuid,
  userName: Type.String(),
  /** How the request was authenticated. */
  auth: AccessAuth,
  tokenId: Nullable(Uuid),
  /** The token's name and prefix, as they are now; null for a session or a deleted token. */
  tokenName: Nullable(Type.String()),
  tokenPrefix: Nullable(Type.String()),
  method: Type.String(),
  /** The route as registered (`/api/w/:ws/cmd/labels.purge`). */
  route: Type.String(),
  path: Type.String(),
  status: Type.Integer(),
  /** The client's User-Agent header, cut to 200 characters. */
  userAgent: Nullable(Type.String()),
});

export const AccessLogQuery = Type.Object({
  /** Only requests at or after this time (ISO 8601). */
  since: Type.Optional(Type.String({ format: "date-time" })),
  /** Only requests before this entry id (paging: pass the last id of the previous page). */
  before: Type.Optional(Type.String({ pattern: "^[0-9]+$" })),
  auth: Type.Optional(AccessAuth),
  userId: Type.Optional(Uuid),
  tokenId: Type.Optional(Uuid),
  limit: Type.Optional(Type.Integer({ minimum: 1, maximum: 200 })),
});

export const TokenRequestQuery = Type.Object({
  limit: Type.Optional(Type.Integer({ minimum: 1, maximum: 200 })),
});

export type ApiToken = Static<typeof ApiTokenSchema>;
export type TokenCreate = Static<typeof TokenCreateBody>;
export type TokenCreated = Static<typeof TokenCreatedSchema>;
export type AccessEntry = Static<typeof AccessEntrySchema>;
export type AccessLogFilter = Static<typeof AccessLogQuery>;

/** Permissions no token carries: tokens are made and revoked by people, signed in. */
export const UNSCOPED_AREAS = ["tokens"] as const;

/** Whether a permission can be a token scope at all. */
export function isScopable(permission: string): boolean {
  return !(UNSCOPED_AREAS as readonly string[]).includes(permission.split(".")[0]);
}

/** The scopes a person with `role` may give a token they make: the permissions their role holds,
 * token permissions aside, in name order. */
export function tokenScopes(role: Role | string | null | undefined): Permission[] {
  return (Object.keys(PERMISSIONS) as Permission[]).filter((permission) => isScopable(permission) && can(role, permission)).sort();
}
