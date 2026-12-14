// `dockctl members`: a workspace's people, for ops (docs/runbooks/ops-console.md).
//
//   dockctl members list <slug> [--role ROLE] [--match TEXT] [--json]
//       everyone in the workspace: email, name, role, member since, their last API call there and
//       how many live API tokens they hold there
//   dockctl members show <slug> <email> [--json]
//       one person: their membership, their other workspaces, their tokens and sessions, and when
//       they last changed something or called the API there
//   dockctl members add <slug> <email> <role> --ticket T [--note TEXT]
//   dockctl members role <slug> <email> <role> --ticket T [--note TEXT]
//   dockctl members remove <slug> <email> --ticket T [--note TEXT]
//       the writes ops make for a workspace that cannot make them itself (its last owner left, an
//       account moved): they write `memberships` directly, as the directory sync does, and each is
//       recorded in ops_audit with the ticket. A workspace always keeps an owner: the console refuses
//       to demote or remove its last one. Removing someone who still holds live API tokens in the
//       workspace is refused until the tokens are revoked (`dockctl tokens revoke`).
//
// Inside a workspace, owners and admins change roles on the Members page; that is recorded in the
// workspace's activity log. Prefer it whenever someone there can make the change.
import { psqlScript } from "./db.mjs";
import { opsWrite, parseArgs, requireTicket, personOf, printFields, printRows, roleArg, rolesOf, utc, workspaceOf } from "./lib/console.mjs";

const USAGE = `usage: dockctl members list <slug> [--role ROLE] [--match TEXT] [--json]
       dockctl members show <slug> <email> [--json]
       dockctl members add <slug> <email> <role> --ticket T [--note TEXT]
       dockctl members role <slug> <email> <role> --ticket T [--note TEXT]
       dockctl members remove <slug> <email> --ticket T [--note TEXT]`;

const WRITE = { options: { "--ticket": "text", "--note": "text" } };

function list(argv) {
  const { args, options, flags } = parseArgs(
    argv,
    { flags: ["--json"], options: { "--role": "text", "--match": "text" }, positional: [1, 1] },
    USAGE,
  );
  const ws = workspaceOf(args[0]);
  const role = options["--role"] ? roleArg(options["--role"]) : "";
  const rows = psqlScript(
    `SELECT u.email, u.display_name, m.role::text, ${utc("m.created_at")},
            (SELECT ${utc("max(a.at)")} FROM access_log a WHERE a.workspace_id = m.workspace_id AND a.user_id = m.user_id),
            (SELECT count(*) FROM api_tokens t WHERE t.workspace_id = m.workspace_id AND t.user_id = m.user_id
               AND t.revoked_at IS NULL AND (t.expires_at IS NULL OR t.expires_at > now()))
     FROM memberships m JOIN directory.users u ON u.id = m.user_id
     WHERE m.workspace_id = :'id'
       AND (:'role' = '' OR m.role::text = :'role')
       AND (:'match' = '' OR u.email ILIKE '%' || :'match' || '%' OR u.display_name ILIKE '%' || :'match' || '%')
     ORDER BY m.role, lower(u.display_name), u.email`,
    { id: ws.id, role, match: options["--match"] ?? "" },
  );
  printRows(["email", "name", "role", "since", "last API call", "live tokens"], rows, {
    json: flags.has("--json"),
    empty: `(no members in ${ws.slug} match)`,
  });
}

/** The person's membership in the workspace: { id, role, since } or null. */
function membershipOf(ws, person) {
  const rows = psqlScript(
    `SELECT id, role::text, ${utc("created_at")} FROM memberships WHERE workspace_id = :'ws' AND user_id = :'user'`,
    { ws: ws.id, user: person.id },
  );
  if (!rows.length) return null;
  const [id, role, since] = rows[0];
  return { id, role, since };
}

function show(argv) {
  const { args, flags } = parseArgs(argv, { flags: ["--json"], positional: [2, 2] }, USAGE);
  const ws = workspaceOf(args[0]);
  const person = personOf(args[1]);
  const membership = membershipOf(ws, person);
  if (!membership) throw new Error(`${person.email} is not a member of ${ws.slug}`);
  const elsewhere = psqlScript(
    `SELECT w.slug, m.role::text FROM memberships m JOIN workspaces w ON w.id = m.workspace_id
     WHERE m.user_id = :'user' AND m.workspace_id <> :'ws' ORDER BY w.slug`,
    { user: person.id, ws: ws.id },
  );
  const tokens = psqlScript(
    `SELECT prefix, name,
            CASE WHEN revoked_at IS NOT NULL THEN 'revoked'
                 WHEN expires_at IS NOT NULL AND expires_at <= now() THEN 'expired' ELSE 'live' END,
            ${utc("last_used_at")}
     FROM api_tokens WHERE workspace_id = :'ws' AND user_id = :'user' ORDER BY created_at DESC`,
    { ws: ws.id, user: person.id },
  );
  const [[sessions, newest, lastChange, lastCall]] = psqlScript(
    `SELECT (SELECT count(*) FROM sessions WHERE user_id = :'user' AND expires_at > now()),
            (SELECT ${utc("max(created_at)")} FROM sessions WHERE user_id = :'user' AND expires_at > now()),
            (SELECT ${utc("max(at)")} FROM activity_events WHERE workspace_id = :'ws' AND actor_id = :'user'),
            (SELECT ${utc("max(at)")} FROM access_log WHERE workspace_id = :'ws' AND user_id = :'user')`,
    { ws: ws.id, user: person.id },
  );
  if (flags.has("--json")) {
    process.stdout.write(JSON.stringify({
      email: person.email, name: person.name, userId: person.id, workspace: ws.slug,
      role: membership.role, since: membership.since,
      otherWorkspaces: elsewhere.map(([slug, role]) => ({ slug, role })),
      tokens: tokens.map(([prefix, name, state, lastUsed]) => ({ prefix, name, state, lastUsed })),
      liveSessions: Number(sessions), newestSession: newest, lastChange, lastApiCall: lastCall,
    }, null, 2) + "\n");
    return;
  }
  printFields([
    ["person", `${person.name} <${person.email}>`],
    ["user id", person.id],
    ["workspace", ws.slug],
    ["role", membership.role],
    ["member since", membership.since],
    ["other workspaces", elsewhere.map(([slug, role]) => `${slug} (${role})`).join(", ")],
    ["API tokens here", tokens.map(([prefix, name, state]) => `${prefix} "${name}" ${state}`).join("; ")],
    ["live sessions", Number(sessions) ? `${sessions}, newest started ${newest}` : "0"],
    ["last change here", lastChange],
    ["last API call here", lastCall],
  ]);
}

/** Owners of the workspace other than `person`. */
function otherOwners(ws, person) {
  const [highest] = rolesOf();
  return Number(psqlScript(
    "SELECT count(*) FROM memberships WHERE workspace_id = :'ws' AND user_id <> :'user' AND role = :'role'::member_role",
    { ws: ws.id, user: person.id, role: highest },
  )[0][0]);
}

function add(argv) {
  const { args, options } = parseArgs(argv, { ...WRITE, positional: [3, 3] }, USAGE);
  requireTicket(options, "members.add");
  const ws = workspaceOf(args[0]);
  const person = personOf(args[1]);
  const role = roleArg(args[2]);
  if (membershipOf(ws, person)) throw new Error(`${person.email} is already a member of ${ws.slug}; to change the role: dockctl members role`);
  opsWrite(
    "INSERT INTO memberships (workspace_id, user_id, role) VALUES (:'ws', :'user', :'role'::member_role)",
    { ws: ws.id, user: person.id, role },
    { action: "members.add", slug: ws.slug, target: `${person.email} ${role}`, ticket: options["--ticket"], note: options["--note"] },
  );
  console.log(`members: ${person.email} is now ${role} in ${ws.slug}`);
}

function changeRole(argv) {
  const { args, options } = parseArgs(argv, { ...WRITE, positional: [3, 3] }, USAGE);
  requireTicket(options, "members.role");
  const ws = workspaceOf(args[0]);
  const person = personOf(args[1]);
  const role = roleArg(args[2]);
  const membership = membershipOf(ws, person);
  if (!membership) throw new Error(`${person.email} is not a member of ${ws.slug}; to add them: dockctl members add`);
  if (membership.role === role) {
    console.log(`members: ${person.email} is already ${role} in ${ws.slug}; nothing changed`);
    return;
  }
  const [highest] = rolesOf();
  if (membership.role === highest && otherOwners(ws, person) === 0) {
    throw new Error(`${person.email} is the last ${highest} of ${ws.slug}; make someone else ${highest} first`);
  }
  opsWrite(
    "UPDATE memberships SET role = :'role'::member_role WHERE workspace_id = :'ws' AND user_id = :'user'",
    { ws: ws.id, user: person.id, role },
    { action: "members.role", slug: ws.slug, target: `${person.email} ${membership.role}->${role}`, ticket: options["--ticket"],
      note: options["--note"] },
  );
  console.log(`members: ${person.email} is now ${role} in ${ws.slug} (was ${membership.role})`);
}

function remove(argv) {
  const { args, options } = parseArgs(argv, { ...WRITE, positional: [2, 2] }, USAGE);
  requireTicket(options, "members.remove");
  const ws = workspaceOf(args[0]);
  const person = personOf(args[1]);
  const membership = membershipOf(ws, person);
  if (!membership) throw new Error(`${person.email} is not a member of ${ws.slug}`);
  const [highest] = rolesOf();
  if (membership.role === highest && otherOwners(ws, person) === 0) {
    throw new Error(`${person.email} is the last ${highest} of ${ws.slug}; make someone else ${highest} first`);
  }
  const live = psqlScript(
    `SELECT prefix FROM api_tokens WHERE workspace_id = :'ws' AND user_id = :'user'
       AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now()) ORDER BY created_at`,
    { ws: ws.id, user: person.id },
  ).map((row) => row[0]);
  if (live.length) {
    throw new Error(`${person.email} holds ${live.length} live API token(s) in ${ws.slug} (${live.join(", ")}); ` +
      "revoke them first with dockctl tokens revoke");
  }
  opsWrite(
    "DELETE FROM memberships WHERE workspace_id = :'ws' AND user_id = :'user'",
    { ws: ws.id, user: person.id },
    { action: "members.remove", slug: ws.slug, target: `${person.email} ${membership.role}`, ticket: options["--ticket"],
      note: options["--note"] },
  );
  console.log(`members: ${person.email} is no longer a member of ${ws.slug} (was ${membership.role})`);
}

export function membersCommand(argv) {
  const [sub, ...rest] = argv;
  if (sub === "list") list(rest);
  else if (sub === "show") show(rest);
  else if (sub === "add") add(rest);
  else if (sub === "role") changeRole(rest);
  else if (sub === "remove") remove(rest);
  else throw new Error(USAGE);
}
