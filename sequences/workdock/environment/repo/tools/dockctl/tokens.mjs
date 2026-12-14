// `dockctl tokens`: API tokens and the access log, for ops (docs/adr/0009-api-tokens.md,
// docs/runbooks/ops-console.md).
//
//   dockctl tokens list <slug> [--user EMAIL] [--all] [--json]
//       the workspace's live tokens (--all: revoked and expired ones too), newest first: prefix,
//       name, owner, role, scopes, made, last used, expiry, state
//   dockctl tokens show <slug> <prefix> [--json]
//       one token, with its last ten requests
//   dockctl tokens requests <slug> [--token PREFIX] [--user EMAIL] [--auth token|session]
//                                 [--since TIME] [--status CODE|4xx|5xx] [--limit N] [--json]
//       the access log, newest first (every token request, and every command and extension
//       request however it was made)
//   dockctl tokens unused <slug> [--days N]
//       live tokens nobody has used for N days (default 90, as the Tokens page marks them)
//   dockctl tokens revoke <slug> <prefix> --by EMAIL --ticket T [--note TEXT]
//       revoke a token at someone's request: EMAIL is who asked, and must be the token's owner or
//       someone whose role in the workspace holds `tokens.manage` in the permission map. The token
//       row records them as the one who revoked it, as if they had pressed Revoke on the Tokens
//       page; ops_audit records who ran the console
//
// A prefix is the 12 characters people see (`wdp_` and 8 more); no bearer is ever stored or shown.
import { existsSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { psqlScript } from "./db.mjs";
import { ago, opsWrite, parseArgs, requireTicket, personOf, printFields, printRows, utc, workspaceOf } from "./lib/console.mjs";

const USAGE = `usage: dockctl tokens list <slug> [--user EMAIL] [--all] [--json]
       dockctl tokens show <slug> <prefix> [--json]
       dockctl tokens requests <slug> [--token PREFIX] [--user EMAIL] [--auth token|session] [--since TIME]
                               [--status CODE|4xx|5xx] [--limit N] [--json]
       dockctl tokens unused <slug> [--days N]
       dockctl tokens revoke <slug> <prefix> --by EMAIL --ticket T [--note TEXT]`;

const PREFIX = /^wdp_[A-Za-z0-9_-]{8}$/;
const STATE = `CASE WHEN t.revoked_at IS NOT NULL THEN 'revoked'
                    WHEN t.expires_at IS NOT NULL AND t.expires_at <= now() THEN 'expired' ELSE 'live' END`;

function prefixArg(value) {
  if (!PREFIX.test(value)) throw new Error(`${value} is not a token prefix (wdp_ and 8 characters, as the Tokens page shows it)`);
  return value;
}

/** The token of the workspace with this prefix (prefixes are not unique: refuse when two match). */
function tokenOf(ws, prefix) {
  const rows = psqlScript(
    `SELECT t.id, t.prefix, t.name, u.email, t.user_id, ${STATE}
     FROM api_tokens t JOIN directory.users u ON u.id = t.user_id
     WHERE t.workspace_id = :'ws' AND t.prefix = :'prefix' ORDER BY t.created_at DESC`,
    { ws: ws.id, prefix },
  );
  if (!rows.length) throw new Error(`no token ${prefix} in ${ws.slug}`);
  if (rows.length > 1) throw new Error(`${rows.length} tokens in ${ws.slug} have the prefix ${prefix}; revoke on the Tokens page, by name`);
  const [id, , name, owner, userId, state] = rows[0];
  return { id, prefix, name, owner, userId, state };
}

function list(argv) {
  const { args, options, flags } = parseArgs(
    argv,
    { flags: ["--json", "--all"], options: { "--user": "text" }, positional: [1, 1] },
    USAGE,
  );
  const ws = workspaceOf(args[0]);
  const user = options["--user"] ? personOf(options["--user"]).id : "";
  const rows = psqlScript(
    `SELECT t.prefix, t.name, u.email, t.role::text, array_to_string(t.scopes, ','), ${utc("t.created_at")},
            ${utc("t.last_used_at")}, ${utc("t.expires_at")}, ${STATE}
     FROM api_tokens t JOIN directory.users u ON u.id = t.user_id
     WHERE t.workspace_id = :'ws' AND (:'user' = '' OR t.user_id = nullif(:'user', '')::uuid)
       AND (:'all' = 'yes' OR (t.revoked_at IS NULL AND (t.expires_at IS NULL OR t.expires_at > now())))
     ORDER BY t.created_at DESC, t.id`,
    { ws: ws.id, user, all: flags.has("--all") ? "yes" : "no" },
  );
  printRows(["prefix", "name", "owner", "role", "scopes", "made", "last used", "expires", "state"], rows, {
    json: flags.has("--json"),
    empty: `(no ${flags.has("--all") ? "" : "live "}tokens in ${ws.slug}${user ? " for that person" : ""})`,
  });
}

const REQUEST_COLUMNS = `${utc("a.at")}, u.email, a.auth, coalesce(t.prefix, ''), a.method, a.route, a.path, a.status::text,
  coalesce(a.user_agent, '')`;
const REQUEST_HEADER = ["at", "who", "auth", "token", "method", "route", "path", "status", "user agent"];

function show(argv) {
  const { args, flags } = parseArgs(argv, { flags: ["--json"], positional: [2, 2] }, USAGE);
  const ws = workspaceOf(args[0]);
  const token = tokenOf(ws, prefixArg(args[1]));
  const [[name, owner, role, scopes, made, lastUsed, expires, revoked, revokedBy, state]] = psqlScript(
    `SELECT t.name, u.email, t.role::text, array_to_string(t.scopes, ', '), ${utc("t.created_at")}, ${utc("t.last_used_at")},
            ${utc("t.expires_at")}, ${utc("t.revoked_at")}, coalesce(r.email, ''), ${STATE}
     FROM api_tokens t JOIN directory.users u ON u.id = t.user_id LEFT JOIN directory.users r ON r.id = t.revoked_by
     WHERE t.id = :'id'`,
    { id: token.id },
  );
  const requests = psqlScript(
    `SELECT ${REQUEST_COLUMNS} FROM access_log a JOIN directory.users u ON u.id = a.user_id
     LEFT JOIN api_tokens t ON t.id = a.token_id
     WHERE a.workspace_id = :'ws' AND a.token_id = :'id' ORDER BY a.at DESC, a.id DESC LIMIT 10`,
    { ws: ws.id, id: token.id },
  );
  if (flags.has("--json")) {
    process.stdout.write(JSON.stringify({
      prefix: token.prefix, name, owner, role, scopes: scopes.split(", ").filter(Boolean), made, lastUsed, expires,
      revoked, revokedBy, state,
      requests: requests.map(([at, , auth, , method, route, path, status, userAgent]) => ({ at, auth, method, route, path,
        status: Number(status), userAgent })),
    }, null, 2) + "\n");
    return;
  }
  printFields([
    ["token", `${token.prefix} "${name}"`],
    ["owner", owner],
    ["role", role],
    ["scopes", scopes],
    ["made", made],
    ["last used", lastUsed ? `${lastUsed} (${ago(lastUsed)})` : "never"],
    ["expires", expires || "never"],
    ["state", revoked ? `${state} ${revoked} by ${revokedBy}` : state],
  ]);
  console.log("");
  printRows(REQUEST_HEADER, requests, { empty: "(no requests with this token)" });
}

function requests(argv) {
  const { args, options, flags } = parseArgs(
    argv,
    {
      flags: ["--json"],
      options: { "--token": "text", "--user": "text", "--auth": "text", "--since": "text", "--status": "text", "--limit": "int" },
      positional: [1, 1],
    },
    USAGE,
  );
  const ws = workspaceOf(args[0]);
  const auth = options["--auth"] ?? "";
  if (auth && !["token", "session"].includes(auth)) throw new Error("--auth is token or session");
  const status = options["--status"] ?? "";
  if (status && !/^([1-5]xx|[1-5]\d\d)$/.test(status)) throw new Error("--status is a status code (403) or a class (4xx)");
  const limit = Math.min(options["--limit"] ?? 50, 5000);
  const rows = psqlScript(
    `SELECT ${REQUEST_COLUMNS}
     FROM access_log a JOIN directory.users u ON u.id = a.user_id LEFT JOIN api_tokens t ON t.id = a.token_id
     WHERE a.workspace_id = :'ws'
       AND (:'token' = '' OR t.prefix = :'token')
       AND (:'user' = '' OR a.user_id = nullif(:'user', '')::uuid)
       AND (:'auth' = '' OR a.auth = :'auth')
       AND (:'since' = '' OR a.at >= nullif(:'since', '')::timestamptz)
       AND (:'status' = '' OR a.status::text LIKE replace(:'status', 'x', '_'))
     ORDER BY a.at DESC, a.id DESC LIMIT :limit`,
    {
      ws: ws.id,
      token: options["--token"] ? prefixArg(options["--token"]) : "",
      user: options["--user"] ? personOf(options["--user"]).id : "",
      auth,
      since: options["--since"] ?? "",
      status,
      limit,
    },
  );
  printRows(REQUEST_HEADER, rows, { json: flags.has("--json"), empty: `(no requests in ${ws.slug} match)` });
}

function unused(argv) {
  const { args, options } = parseArgs(argv, { options: { "--days": "int" }, positional: [1, 1] }, USAGE);
  const ws = workspaceOf(args[0]);
  const days = options["--days"] ?? 90;
  const rows = psqlScript(
    `SELECT t.prefix, t.name, u.email, ${utc("t.created_at")}, ${utc("t.last_used_at")}
     FROM api_tokens t JOIN directory.users u ON u.id = t.user_id
     WHERE t.workspace_id = :'ws' AND t.revoked_at IS NULL AND (t.expires_at IS NULL OR t.expires_at > now())
       AND coalesce(t.last_used_at, t.created_at) < now() - make_interval(days => :days)
     ORDER BY coalesce(t.last_used_at, t.created_at), t.prefix`,
    { ws: ws.id, days },
  );
  printRows(["prefix", "name", "owner", "made", "last used"], rows, {
    empty: `(every live token in ${ws.slug} was used in the last ${days} days)`,
  });
}

/** The permission map of the built shared package (deploy builds it): `can(role, permission)`. */
async function permissionMap(root) {
  const built = join(root, "packages/shared/dist/permissions.js");
  if (!existsSync(built)) throw new Error("no build of packages/shared: run `bin/dockctl deploy --component build` first");
  return import(pathToFileURL(built).href);
}

async function revoke(root, argv) {
  const { args, options } = parseArgs(
    argv,
    { options: { "--by": "text", "--ticket": "text", "--note": "text" }, positional: [2, 2] },
    USAGE,
  );
  requireTicket(options, "tokens.revoke");
  if (!options["--by"]) throw new Error(`--by: who asked for the token to be revoked\n${USAGE}`);
  const ws = workspaceOf(args[0]);
  const token = tokenOf(ws, prefixArg(args[1]));
  const by = personOf(options["--by"]);
  if (token.state === "revoked") {
    console.log(`tokens: ${token.prefix} is already revoked; nothing changed`);
    return;
  }
  if (by.id !== token.userId) {
    const role = psqlScript("SELECT role::text FROM memberships WHERE workspace_id = :'ws' AND user_id = :'user'", {
      ws: ws.id,
      user: by.id,
    })[0]?.[0];
    const { can } = await permissionMap(root);
    if (!can(role, "tokens.manage")) {
      throw new Error(`${by.email} may not revoke ${token.owner}'s token: only its owner, or someone with tokens.manage in ${ws.slug}`);
    }
  }
  opsWrite(
    "UPDATE api_tokens SET revoked_at = now(), revoked_by = :'by' WHERE id = :'id' AND revoked_at IS NULL",
    { by: by.id, id: token.id },
    { action: "tokens.revoke", slug: ws.slug, target: `${token.prefix} ${token.owner}`, ticket: options["--ticket"],
      note: options["--note"] ?? `asked by ${by.email}` },
  );
  console.log(`tokens: revoked ${token.prefix} "${token.name}" (${token.owner}) in ${ws.slug}`);
}

export async function tokensCommand(root, argv) {
  const [sub, ...rest] = argv;
  if (sub === "list") list(rest);
  else if (sub === "show") show(rest);
  else if (sub === "requests") requests(rest);
  else if (sub === "unused") unused(rest);
  else if (sub === "revoke") await revoke(root, rest);
  else throw new Error(USAGE);
}
