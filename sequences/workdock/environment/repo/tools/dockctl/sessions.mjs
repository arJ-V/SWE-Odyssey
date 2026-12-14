// `dockctl sessions`: who is signed in, and signing someone out, for ops
// (docs/runbooks/ops-console.md).
//
//   dockctl sessions list <slug> [--user EMAIL] [--json]
//       the live sessions of the workspace's members: who, when they signed in, when the session
//       ends, and its id (the first 12 characters of the stored hash: the cookie itself is never
//       stored, so nobody can read one back from here)
//   dockctl sessions end <email> [--session ID] --ticket T [--note TEXT]
//       sign a person out: every session they have (a session is the person's, in every workspace
//       they belong to), or the one whose id starts with ID. For a lost or stolen device, or an
//       account that must stop working at once. Their API tokens are separate credentials:
//       `dockctl tokens revoke`
//   dockctl sessions prune [--ticket T]
//       delete sessions that have ended (expired); they let nobody in, this only tidies the table
//
// Each write is recorded in ops_audit (workspace `*`: sessions belong to people, not workspaces).
import { psqlScript } from "./db.mjs";
import { opsWrite, parseArgs, requireTicket, personOf, printRows, utc, workspaceOf } from "./lib/console.mjs";

const USAGE = `usage: dockctl sessions list <slug> [--user EMAIL] [--json]
       dockctl sessions end <email> [--session ID] --ticket T [--note TEXT]
       dockctl sessions prune [--ticket T]`;

const ID_LENGTH = 12;

function list(argv) {
  const { args, options, flags } = parseArgs(argv, { flags: ["--json"], options: { "--user": "text" }, positional: [1, 1] }, USAGE);
  const ws = workspaceOf(args[0]);
  const user = options["--user"] ? personOf(options["--user"]).id : "";
  const rows = psqlScript(
    `SELECT u.email, u.display_name, ${utc("s.created_at")}, ${utc("s.expires_at")}, left(s.token_hash, ${ID_LENGTH})
     FROM sessions s
     JOIN memberships m ON m.user_id = s.user_id AND m.workspace_id = :'ws'
     JOIN directory.users u ON u.id = s.user_id
     WHERE s.expires_at > now() AND (:'user' = '' OR s.user_id = nullif(:'user', '')::uuid)
     ORDER BY s.created_at DESC, s.token_hash`,
    { ws: ws.id, user },
  );
  printRows(["email", "name", "signed in", "ends", "session"], rows, {
    json: flags.has("--json"),
    empty: `(no live sessions of ${ws.slug}'s members${user ? " for that person" : ""})`,
  });
}

function end(argv) {
  const { args, options } = parseArgs(
    argv,
    { options: { "--session": "text", "--ticket": "text", "--note": "text" }, positional: [1, 1] },
    USAGE,
  );
  requireTicket(options, "sessions.end");
  const person = personOf(args[0]);
  const id = options["--session"] ?? "";
  if (id && !/^[0-9a-f]{6,64}$/.test(id)) throw new Error("--session takes the session id `sessions list` prints (6 or more hex characters)");
  const matching = psqlScript(
    "SELECT left(token_hash, :len) FROM sessions WHERE user_id = :'user' AND (:'id' = '' OR token_hash LIKE :'id' || '%')",
    { user: person.id, id, len: ID_LENGTH },
  );
  if (!matching.length) {
    console.log(`sessions: ${person.email} has no session${id ? ` ${id}` : ""}; nothing changed`);
    return;
  }
  if (id && matching.length > 1) throw new Error(`--session ${id} matches ${matching.length} sessions; give more of the id`);
  opsWrite(
    "DELETE FROM sessions WHERE user_id = :'user' AND (:'id' = '' OR token_hash LIKE :'id' || '%')",
    { user: person.id, id },
    { action: "sessions.end", slug: "*", target: `${person.email}${id ? ` ${matching[0][0]}` : ` (${matching.length})`}`,
      ticket: options["--ticket"], note: options["--note"] },
  );
  console.log(`sessions: ended ${matching.length} session(s) of ${person.email}`);
}

function prune(argv) {
  const { options } = parseArgs(argv, { options: { "--ticket": "text" } }, USAGE);
  const rows = opsWrite(
    "WITH gone AS (DELETE FROM sessions WHERE expires_at <= now() RETURNING 1) SELECT count(*) FROM gone",
    {},
    { action: "sessions.prune", slug: "*", target: "expired", ticket: options["--ticket"] ?? "housekeeping" },
  );
  const count = rows.find((row) => /^\d+$/.test(row[0]))?.[0] ?? "0";
  console.log(`sessions: deleted ${count} expired session(s)`);
}

export function sessionsCommand(argv) {
  const [sub, ...rest] = argv;
  if (sub === "list") list(rest);
  else if (sub === "end") end(rest);
  else if (sub === "prune") prune(rest);
  else throw new Error(USAGE);
}
