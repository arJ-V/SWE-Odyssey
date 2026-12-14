// Ops views of what happened, read-only:
//
//   dockctl activity <slug> [--since TIME] [--entity E] [--limit N]
//       the workspace's activity log (docs/adr/0007-activity-log.md), newest first: when, who, what
//       (the command or route), the command it ran under (via), the entity, and the values before
//       and after
//   dockctl activity --ops [<slug>] [--since TIME] [--limit N]
//       what ops did through the console (ops_audit: `dockctl ext ...`), newest first
//
// TIME is anything Postgres reads as a timestamptz (2026-01-15, '2026-01-15 09:00Z').
import { psqlScript } from "./db.mjs";

const USAGE = "usage: dockctl activity <slug> [--since TIME] [--entity E] [--limit N] | activity --ops [<slug>] [--since TIME] [--limit N]";

function parse(args) {
  const out = { ops: false, slug: null, since: null, entity: null, limit: 50 };
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    const value = () => {
      const next = args[++i];
      if (next === undefined) throw new Error(USAGE);
      return next;
    };
    if (arg === "--ops") out.ops = true;
    else if (arg === "--since") out.since = value();
    else if (arg === "--entity") out.entity = value();
    else if (arg === "--limit") {
      out.limit = Number(value());
      if (!Number.isInteger(out.limit) || out.limit < 1 || out.limit > 5000) throw new Error("--limit is 1 to 5000");
    } else if (arg.startsWith("--") || out.slug !== null) throw new Error(USAGE);
    else out.slug = arg;
  }
  if (!out.ops && !out.slug) throw new Error(USAGE);
  return out;
}

function compact(value) {
  if (value === "" || value === undefined) return "";
  return value.length > 160 ? `${value.slice(0, 157)}...` : value;
}

export function activityCommand(args) {
  const o = parse(args);
  if (o.ops) {
    const rows = psqlScript(
      `SELECT to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"'), actor, action, workspace_slug,
              coalesce(target, ''), coalesce(ticket, ''), coalesce(note, '')
       FROM ops_audit
       WHERE (:'slug' = '' OR workspace_slug = :'slug') AND (:'since' = '' OR at >= nullif(:'since', '')::timestamptz)
       ORDER BY at DESC, id DESC LIMIT :limit`,
      { slug: o.slug ?? "", since: o.since ?? "", limit: o.limit },
    );
    for (const row of rows) console.log(row.join("\t"));
    if (!rows.length) console.log("(no ops changes)");
    return;
  }
  const workspace = psqlScript("SELECT id FROM workspaces WHERE slug = :'slug'", { slug: o.slug });
  if (!workspace.length) throw new Error(`no workspace ${o.slug}`);
  const rows = psqlScript(
    `SELECT to_char(e.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'), coalesce(u.email, '(system)'), e.action,
            coalesce(e.via || coalesce(' ' || e.via_id, ''), ''), e.entity, coalesce(e.entity_id, ''), coalesce(e.key, ''),
            coalesce(e.before::text, ''), coalesce(e.after::text, '')
     FROM activity_events e
     LEFT JOIN directory.users u ON u.id = e.actor_id
     WHERE e.workspace_id = :'workspace'
       AND (:'since' = '' OR e.at >= nullif(:'since', '')::timestamptz)
       AND (:'entity' = '' OR e.entity = :'entity')
     ORDER BY e.at DESC, e.id DESC LIMIT :limit`,
    { workspace: workspace[0][0], since: o.since ?? "", entity: o.entity ?? "", limit: o.limit },
  );
  for (const [at, actor, action, via, entity, entityId, key, before, after] of rows) {
    const what = `${entity}${entityId ? ` ${entityId}` : ""}${key ? ` ${key}` : ""}`;
    const change = before || after ? `${compact(before) || "-"} -> ${compact(after) || "-"}` : "";
    console.log([at, actor, action, via ? `via ${via}` : "", what, change].join("\t"));
  }
  if (!rows.length) console.log("(no activity)");
}
