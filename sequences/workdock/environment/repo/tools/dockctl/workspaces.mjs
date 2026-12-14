// `dockctl workspaces`: what ops look at first (docs/runbooks/ops-console.md). Read-only.
//
//   dockctl workspaces list [--match TEXT] [--json]
//       every workspace: slug, name, members, projects (active and archived), open tasks, created
//   dockctl workspaces show <slug> [--json]
//       one workspace: its people by role, projects, tasks, labels, macros, comments and templates,
//       the extensions this release has and whether each is on there (as `dockctl ext list` shows
//       them), API tokens, signed-in members, and when someone last changed something, called the
//       API, or ops changed something
//
// Changes go through the command for the thing changed: `dockctl members`, `tokens`, `sessions`,
// `ext`, each recorded in ops_audit (docs/runbooks/ops-console.md).
import { psqlScript } from "./db.mjs";
import { readManifests } from "./lib/manifests.mjs";
import { parseArgs, printFields, printRows, rolesOf, utc, workspaceOf } from "./lib/console.mjs";

const USAGE = "usage: dockctl workspaces list [--match TEXT] [--json] | workspaces show <slug> [--json]";

function list(argv) {
  const { options, flags } = parseArgs(argv, { flags: ["--json"], options: { "--match": "text" } }, USAGE);
  const rows = psqlScript(
    `SELECT w.slug, w.name,
            (SELECT count(*) FROM memberships m WHERE m.workspace_id = w.id),
            (SELECT count(*) FROM projects p WHERE p.workspace_id = w.id AND p.status = 'active'),
            (SELECT count(*) FROM projects p WHERE p.workspace_id = w.id AND p.status = 'archived'),
            (SELECT count(*) FROM tasks t JOIN projects p ON p.id = t.project_id
              WHERE t.workspace_id = w.id AND t.state = 'open' AND p.status = 'active'),
            ${utc("w.created_at")}
     FROM workspaces w
     WHERE :'match' = '' OR w.slug ILIKE '%' || :'match' || '%' OR w.name ILIKE '%' || :'match' || '%'
     ORDER BY w.slug`,
    { match: options["--match"] ?? "" },
  );
  printRows(["slug", "name", "members", "active projects", "archived projects", "open tasks", "created"], rows, {
    json: flags.has("--json"),
    empty: "(no workspaces)",
  });
}

/** The switchable extensions of this release, each on or off in the workspace (as `ext list`). */
export function extensionStates(root, workspaceId) {
  const known = readManifests(root).filter((e) => e.manifest && !e.manifest.builtIn).map((e) => e.manifest.id);
  const off = new Set(
    psqlScript("SELECT extension_id FROM workspace_extensions WHERE workspace_id = :'id' AND NOT enabled", { id: workspaceId })
      .map((row) => row[0]),
  );
  return known.map((id) => ({ id, on: !off.has(id) }));
}

function show(root, argv) {
  const { args, flags } = parseArgs(argv, { flags: ["--json"], positional: [1, 1] }, USAGE);
  const ws = workspaceOf(args[0]);
  const byRole = new Map(
    psqlScript("SELECT role::text, count(*) FROM memberships WHERE workspace_id = :'id' GROUP BY role", { id: ws.id }),
  );
  const [counts] = psqlScript(
    `SELECT ${utc("w.created_at")},
            (SELECT count(*) FROM projects WHERE workspace_id = w.id AND status = 'active'),
            (SELECT count(*) FROM projects WHERE workspace_id = w.id AND status = 'archived'),
            (SELECT count(*) FROM tasks WHERE workspace_id = w.id AND state = 'open'),
            (SELECT count(*) FROM tasks WHERE workspace_id = w.id AND state = 'done'),
            (SELECT count(*) FROM labels WHERE workspace_id = w.id),
            (SELECT count(*) FROM macros WHERE workspace_id = w.id),
            (SELECT count(*) FROM macros WHERE workspace_id = w.id AND shared),
            (SELECT count(*) FROM comments WHERE workspace_id = w.id AND deleted_at IS NULL),
            (SELECT count(*) FROM project_templates WHERE workspace_id = w.id),
            (SELECT count(*) FROM api_tokens WHERE workspace_id = w.id AND revoked_at IS NULL
               AND (expires_at IS NULL OR expires_at > now())),
            (SELECT count(*) FROM api_tokens WHERE workspace_id = w.id),
            (SELECT count(DISTINCT s.user_id) FROM sessions s JOIN memberships m ON m.user_id = s.user_id
              WHERE m.workspace_id = w.id AND s.expires_at > now()),
            (SELECT ${utc("max(at)")} FROM activity_events WHERE workspace_id = w.id),
            (SELECT ${utc("max(at)")} FROM access_log WHERE workspace_id = w.id),
            (SELECT ${utc("max(at)")} FROM ops_audit WHERE workspace_slug = w.slug)
     FROM workspaces w WHERE w.id = :'id'`,
    { id: ws.id },
  );
  const [created, active, archived, open, done, labels, macros, shared, comments, templates, liveTokens, allTokens,
    signedIn, lastActivity, lastRequest, lastOps] = counts;
  const roles = rolesOf().map((role) => [role, Number(byRole.get(role) ?? 0)]);
  const extensions = extensionStates(root, ws.id);
  if (flags.has("--json")) {
    const summary = {
      slug: ws.slug, name: ws.name, id: ws.id, created,
      members: Object.fromEntries(roles),
      projects: { active: Number(active), archived: Number(archived) },
      tasks: { open: Number(open), done: Number(done) },
      labels: Number(labels), macros: { all: Number(macros), shared: Number(shared) },
      comments: Number(comments), templates: Number(templates),
      extensions: Object.fromEntries(extensions.map((e) => [e.id, e.on])),
      tokens: { live: Number(liveTokens), all: Number(allTokens) },
      signedInMembers: Number(signedIn),
      lastActivity, lastRequest, lastOpsChange: lastOps,
    };
    process.stdout.write(JSON.stringify(summary, null, 2) + "\n");
    return;
  }
  const total = roles.reduce((sum, [, n]) => sum + n, 0);
  printFields([
    ["workspace", `${ws.slug} (${ws.name})`],
    ["id", ws.id],
    ["created", created],
    ["members", `${total}: ${roles.map(([role, n]) => `${n} ${role}`).join(", ")}`],
    ["projects", `${active} active, ${archived} archived`],
    ["tasks", `${open} open, ${done} done`],
    ["labels", labels],
    ["macros", `${macros} (${shared} shared)`],
    ["comments", comments],
    ["templates", templates],
    ["extensions", extensions.map((e) => `${e.id} ${e.on ? "on" : "off"}`).join(", ")],
    ["API tokens", `${liveTokens} live (${allTokens} made)`],
    ["signed in", `${signedIn} member(s) with a live session`],
    ["last change", lastActivity],
    ["last API call", lastRequest],
    ["last ops change", lastOps],
  ]);
}

export function workspacesCommand(root, argv) {
  const [sub, ...rest] = argv;
  if (sub === "list") list(rest);
  else if (sub === "show") show(root, rest);
  else throw new Error(USAGE);
}
