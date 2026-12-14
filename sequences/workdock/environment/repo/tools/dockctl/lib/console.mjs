// What the ops console's commands share (`dockctl workspaces|members|sessions|tokens`,
// docs/runbooks/ops-console.md): reading their arguments, finding a workspace or a person, printing
// rows, and the rule every console write follows: the change and its `ops_audit` row are one
// transaction, so nothing ops change is unrecorded and nothing recorded did not happen.
import { opsActor, psqlScript } from "../db.mjs";

/** A timestamptz column as the console prints it: UTC, to the minute. */
export function utc(column) {
  return `coalesce(to_char(${column} AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"'), '')`;
}

/**
 * Reads `argv` against a spec: `flags` (names without a value), `options` (names that take one;
 * `{ "--limit": "int" }` makes it a positive integer) and `positional` (how many plain arguments, as
 * [min, max]). Throws the usage line on anything else.
 */
export function parseArgs(argv, { flags = [], options = {}, positional = [0, 0] }, usage) {
  const out = { flags: new Set(), options: {}, args: [] };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (flags.includes(arg)) {
      out.flags.add(arg);
    } else if (Object.prototype.hasOwnProperty.call(options, arg)) {
      const value = argv[++i];
      if (value === undefined || value.startsWith("--")) throw new Error(`${arg} needs a value\n${usage}`);
      if (options[arg] === "int") {
        const n = Number(value);
        if (!Number.isInteger(n) || n < 1) throw new Error(`${arg} is a whole number from 1\n${usage}`);
        out.options[arg] = n;
      } else {
        out.options[arg] = value;
      }
    } else if (arg.startsWith("--")) {
      throw new Error(`unknown option ${arg}\n${usage}`);
    } else {
      out.args.push(arg);
    }
  }
  const [min, max] = positional;
  if (out.args.length < min || out.args.length > max) throw new Error(usage);
  return out;
}

/** The workspace with this slug: { id, slug, name }. */
export function workspaceOf(slug) {
  const rows = psqlScript("SELECT id, slug, name FROM workspaces WHERE slug = :'slug'", { slug });
  if (!rows.length) throw new Error(`no workspace ${slug}`);
  const [id, , name] = rows[0];
  return { id, slug, name };
}

/** A person of the directory by email (case does not matter): { id, email, name }. */
export function personOf(email) {
  const rows = psqlScript(
    "SELECT id, email, display_name FROM directory.users WHERE lower(email) = lower(:'email')",
    { email },
  );
  if (!rows.length) throw new Error(`no one with the email ${email} in the directory`);
  const [id, found, name] = rows[0];
  return { id, email: found, name };
}

/** The roles a membership can have, highest first, as the database's member_role enum has them. */
export function rolesOf() {
  return psqlScript("SELECT unnest(enum_range(NULL::member_role))::text", {}).map((row) => row[0]);
}

/** A role named on the command line, checked against the enum. */
export function roleArg(value) {
  const roles = rolesOf();
  if (!roles.includes(value)) throw new Error(`no role ${value} (roles: ${roles.join(", ")})`);
  return value;
}

/** Prints rows under a header, tab-separated (or as JSON objects keyed by the header with --json). */
export function printRows(header, rows, { json = false, empty = "(nothing)" } = {}) {
  if (json) {
    const keys = header.map((h) => h.replace(/ ([a-z])/g, (_, c) => c.toUpperCase()));
    process.stdout.write(JSON.stringify(rows.map((row) => Object.fromEntries(keys.map((k, i) => [k, row[i] ?? ""]))), null, 2) + "\n");
    return;
  }
  if (!rows.length) {
    console.log(empty);
    return;
  }
  console.log(header.join("\t"));
  for (const row of rows) console.log(row.join("\t"));
}

/** Prints `label: value` lines, labels aligned. */
export function printFields(fields) {
  const width = Math.max(...fields.map(([label]) => label.length));
  for (const [label, value] of fields) console.log(`${`${label}:`.padEnd(width + 2)}${value === "" || value == null ? "-" : value}`);
}

/** Refuses a write that names no ticket, before anything is looked up. */
export function requireTicket(options, action) {
  if (!options["--ticket"]) throw new Error(`${action} changes people's access: name the ticket it is for with --ticket`);
}

/**
 * Runs one console write: `sql` (statements using psql variables, `:'name'`) and its `ops_audit` row
 * in one transaction. `change` is { action, slug, target, ticket, note }; the actor is WD_OPS_ACTOR or
 * the account running the console. Returns the rows the statements print.
 */
export function opsWrite(sql, params, change) {
  requireTicket({ "--ticket": change.ticket }, change.action);
  return psqlScript(
    `BEGIN;
     ${sql.trim().replace(/;?\s*$/, ";")}
     INSERT INTO ops_audit (actor, action, workspace_slug, target, ticket, note)
     VALUES (:'ops_actor', :'ops_action', :'ops_slug', nullif(:'ops_target', ''), :'ops_ticket', nullif(:'ops_note', ''));
     COMMIT;`,
    {
      ...params,
      ops_actor: opsActor(),
      ops_action: change.action,
      ops_slug: change.slug,
      ops_target: change.target ?? "",
      ops_ticket: change.ticket,
      ops_note: change.note ?? "",
    },
  );
}

/** "3 days ago", "in 5 hours", from a UTC timestamp the console printed; "" for "". */
export function ago(stamp, now = Date.now()) {
  if (!stamp) return "";
  const ms = now - Date.parse(stamp);
  const ahead = ms < 0;
  const minutes = Math.round(Math.abs(ms) / 60_000);
  const [n, unit] = minutes < 60 ? [minutes, "minute"] : minutes < 2880 ? [Math.round(minutes / 60), "hour"] : [Math.round(minutes / 1440), "day"];
  const text = `${n} ${unit}${n === 1 ? "" : "s"}`;
  return ahead ? `in ${text}` : `${text} ago`;
}
