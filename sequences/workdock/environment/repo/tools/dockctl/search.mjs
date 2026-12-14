// `dockctl search`: the search index, for ops (docs/adr/0013-search.md).
//
//   dockctl search stats <slug>                       documents per kind, and how many are shown now
//   dockctl search reindex <slug>|--all [--ticket T] [--note TEXT]
//       rebuild the documents from the entity tables (the database's search_reindex): after a
//       change that bypassed the app and changed text (a rename by hand, a restore from backup).
//       Archives, restores and switches need no reindex: what is shown is read when people search.
//       Recorded in ops_audit like every console write.
import { opsActor, psqlScript } from "./db.mjs";

const USAGE = "usage: dockctl search stats <slug> | search reindex <slug>|--all [--ticket T] [--note TEXT]";

function option(args, name) {
  const at = args.indexOf(name);
  if (at < 0) return null;
  const value = args[at + 1];
  if (value === undefined) throw new Error(USAGE);
  args.splice(at, 2);
  return value;
}

function workspaceId(slug) {
  const rows = psqlScript("SELECT id FROM workspaces WHERE slug = :'slug'", { slug });
  if (!rows.length) throw new Error(`no workspace ${slug}`);
  return rows[0][0];
}

function stats(slug) {
  const id = workspaceId(slug);
  const rows = psqlScript(
    `SELECT d.entity, count(*),
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM search_entries e WHERE e.entity = d.entity AND e.entity_id = d.entity_id)),
            coalesce(to_char(max(d.updated_at) AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"'), '')
     FROM search_documents d WHERE d.workspace_id = :'id'
     GROUP BY d.entity ORDER BY d.entity`,
    { id },
  );
  if (!rows.length) {
    console.log(`search: no documents in ${slug}`);
    return;
  }
  console.log(["kind", "documents", "shown", "last written"].join("\t"));
  for (const row of rows) console.log(row.join("\t"));
}

function reindex(slug, ticket, note) {
  const all = slug === "--all";
  const id = all ? "" : workspaceId(slug);
  const rows = psqlScript(
    `BEGIN;
     SELECT search_reindex(nullif(:'id', '')::uuid);
     INSERT INTO ops_audit (actor, action, workspace_slug, target, ticket, note)
     VALUES (:'actor', 'search.reindex', :'slug', 'search_documents', nullif(:'ticket', ''), nullif(:'note', ''));
     COMMIT;`,
    { id, slug: all ? "*" : slug, actor: opsActor(), ticket: ticket ?? "", note: note ?? "" },
  );
  const count = rows.find((row) => /^\d+$/.test(row[0]))?.[0] ?? "0";
  console.log(`search: ${count} document(s) ${all ? "in every workspace" : `in ${slug}`} after the reindex`);
}

export function searchCommand(argv) {
  const args = [...argv];
  const ticket = option(args, "--ticket");
  const note = option(args, "--note");
  const [sub, slug, extra] = args;
  if (!slug || extra !== undefined) throw new Error(USAGE);
  if (sub === "stats" && slug !== "--all") stats(slug);
  else if (sub === "reindex") reindex(slug, ticket, note);
  else throw new Error(USAGE);
}
