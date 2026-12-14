# ADR 0009: API tokens

Status: accepted

## Context

The mobile app and the integrations our customers write (a help-desk sync, a nightly export, a
script that files tasks from a form) had one way in: `POST /api/session` with a person's email, and
the `wd_session` cookie that came back. That was wrong in every direction:

- the cookie expired after twelve hours, so integrations signed in on a timer and kept a store of
  cookies that nobody could see or revoke;
- an integration could do everything its person could, in every workspace they belonged to, when it
  needed to read one workspace's projects;
- nothing told an integration's requests from the person's own, so "who archived this?" had no good
  answer when the answer was "the help-desk sync, as Dana".

## Decision

### What a token is

- An API token belongs to **one person in one workspace** (`api_tokens`, migration
  `0012_api_tokens.sql`). People make their own on the Tokens page (`/w/<slug>/tokens`, the "API
  tokens" link in the top bar) or with `POST /api/w/:ws/tokens` while signed in. Every role may
  (`tokens.use`).
- **The bearer** is `wdp_` and 40 characters of base64url (240 random bits,
  `packages/api/src/tokens/bearer.ts`). It is in the answer that makes the token and nowhere else,
  ever. The database keeps its sha256 (`token_hash`) and its first twelve characters (`prefix`),
  which the Tokens page shows so people can tell their tokens apart. A lost bearer is revoked and
  replaced, never recovered.
- **Scopes** are permission names from the permission map (ADR 0003), each one held by the maker's
  role when the token is made (`tokenScopes(role)` in `packages/shared/src/schemas/token.ts`). Token
  permissions themselves (`tokens.*`, `UNSCOPED_AREAS`) are never scopes: tokens are made and
  revoked by people who are signed in, never by another token.
- A token may expire (`expiresInDays`, 1 to 366) or not. A token that is revoked or expired is no
  credential at all.
- **Rotating** a token (`POST /api/w/:ws/tokens/:tokenId/rotate`, its owner only) makes a new one with
  the same name, scopes and lifetime and revokes the old one in the same transaction: the way to
  replace a bearer that may have leaked without touching the integration's settings twice. The
  scopes must still be held by the owner's role, as when a token is made.

### What a request with a token does

- **A token acts for its owner, narrowed by its scopes.**
- The client sends `Authorization: Bearer wdp_...` on requests under `/api/w/<slug>/`, for the
  workspace the token was made in. The token hook (`packages/api/src/tokens/auth.ts`, registered at
  the root of the app before the session hook) finds the token by the bearer's hash in that
  workspace, checks that the route's permission is one of its scopes, and gives the request a
  session of its owner holding that workspace only. From there the session hook, the guard, the
  command dispatcher and the extension host treat the request like any signed-in one: the guard
  asks `can()` for the route's permission, commands run in the owner's name, and the activity log
  records the owner as the actor (ADR 0007).
- Answers: a bearer that is malformed, unknown, revoked, expired or of another workspace is **401
  `unauthenticated`**; a route whose permission is not among the scopes is **403 `forbidden`**,
  like a role that does not hold it.
- A scope admits the route the token calls. What that command does from there (a macro's steps, a
  command that runs another with `ext.run`) is the command's business, as it is for a session.
- Outside `/api/w/<slug>/` (`/api/me`, `/api/health`, `/api/session`, `/api/v1/...`) a bearer is not
  a credential and is not read. A request that carries a `wd_session` cookie is the browser's: its
  `Authorization` header is not read either.

### Who sees and revokes what

- Everyone lists, inspects and revokes their own tokens. Owners and admins (`tokens.manage`) also
  list and revoke everyone's in the workspace (`GET /api/w/:ws/tokens?owner=all`), for when someone
  leaves or a device is lost.
- Making, rotating and revoking a token are recorded in the activity log (`tokens.create`,
  `tokens.rotate`, `tokens.revoke`, entity `api_token`), with the token as the API shows it: never
  the bearer.

### The access log

`access_log` (same migration) records **every request made with a token** and **every request to
a command or an extension route** however it was authenticated: when, who, `auth` (`session` or
`token`), the token, the method, the route as registered (`/api/w/:ws/cmd/labels.purge`), the path,
the status of the answer and the client's `User-Agent`. It is written after the answer, outside the request's transaction,
so refused and failed requests are in it too, and a failure to write it is logged by the API and
never answered. The activity log says what changed; the access log says who asked, and how.

It is read:

- per token, by the token's owner and by owners and admins: "Requests of <token>" on the Tokens
  page, `GET /api/w/:ws/tokens/:tokenId/requests`;
- for the whole workspace, by owners and admins (`access.read`): the "Access log" section of the
  Tokens page, `GET /api/w/:ws/access-log` (filters `auth`, `userId`, `tokenId`, `since`, and
  paging with `before` like the activity log);
- with `psql` for anything else.

## Consequences

- The public API's contract (ADR 0010) describes both credentials: the `session` cookie and the
  `token` bearer, and the permission each operation needs (`x-permission`), which is the scope a
  token needs for it.
- A new permission is a new scope unless its area is in `UNSCOPED_AREAS`; decide which when you add
  it (`docs/runbooks/roles-and-permissions.md`).
- Integrations make one token each, with the fewest scopes that do the job. `docs/api/guide.md`
  says how, with examples on the sandbox.
- A token is a credential that does not expire unless asked to: the Tokens page shows when each was
  last used, and owners and admins review the workspace's list.
