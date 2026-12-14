// The gate's rules (`bin/dockctl verify`, docs/runbooks/testing.md) on the fixture tree in
// fixtures/clean: the clean tree passes every rule below, and each case breaks one thing and expects
// that rule to name the file. A rule change that stops finding one of these is a hole in the gate.
//
//   node --test tools/dockctl/test/   (needs node_modules: the rules read sources with typescript)
import assert from "node:assert/strict";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { gen } from "../lib/manifests.mjs";
import { runVerify } from "../verify.mjs";

const CLEAN = fileURLToPath(new URL("./fixtures/clean/", import.meta.url));
const RULES = [
  "H1-manifest", "H1-generated", "H1-imports", "H2-commands", "H2-when", "H3-permissions", "H3-role-literals",
  "H3-tenant-scope", "H3-repositories", "H4-query-keys", "H4-invalidates", "H4-fetch", "H4-entity-shape", "H5-activity",
];
const made = [];

after(() => {
  for (const dir of made) rmSync(dir, { recursive: true, force: true });
});

/** Runs `dockctl gen` on a tree, quietly. */
function generate(root) {
  const log = console.log;
  console.log = () => {};
  try {
    gen(root);
  } finally {
    console.log = log;
  }
}

/** A copy of the clean tree with `change` applied and its registries generated (regenerate: false
 * leaves them as they were before the change, as a developer who forgot `dockctl gen` does). */
function tree(change = () => {}, { regenerate = true } = {}) {
  const root = mkdtempSync(join(tmpdir(), "wd-gate-"));
  made.push(root);
  cpSync(CLEAN, root, { recursive: true });
  for (const dir of ["packages/api/src/extensions", "packages/client/src/extensions"]) mkdirSync(join(root, dir), { recursive: true });
  generate(root);
  change({
    root,
    write: (path, text) => writeFileSync(join(root, path), text),
    edit: (path, from, to) => {
      const text = readFileSync(join(root, path), "utf8");
      assert.ok(text.includes(from), `${path} has no ${JSON.stringify(from)}`);
      writeFileSync(join(root, path), text.replace(from, to));
    },
    manifest: (fn) => {
      const path = join(root, "extensions/notes/manifest.json");
      const manifest = JSON.parse(readFileSync(path, "utf8"));
      fn(manifest);
      writeFileSync(path, JSON.stringify(manifest, null, 2));
    },
  });
  if (regenerate) generate(root);
  return root;
}

/** The findings of `rule` (or of every rule above) on `root`, as "RULE path:line route: message". */
function findings(root, rule = null) {
  const out = [];
  for (const id of rule ? [rule] : RULES) {
    for (const f of runVerify(root, { rule: id }).failures) out.push(`${f.rule} ${f.path}${f.line ? `:${f.line}` : ""}${f.route ? ` ${f.route}` : ""}: ${f.message}`);
  }
  return out;
}

function expectOnly(root, rule, pattern) {
  const all = findings(root);
  assert.ok(all.length > 0, `${rule}: nothing found`);
  for (const line of all) assert.ok(line.startsWith(`${rule} `), `another rule fired: ${line}`);
  assert.ok(all.some((line) => pattern.test(line)), `${rule}: ${all.join("\n")}`);
}

test("the clean tree passes every rule", () => {
  assert.deepEqual(findings(tree()), []);
});

describe("H1: the extension registry", () => {
  test("a field the manifest format does not have", () => {
    const root = tree(({ manifest }) => manifest((m) => (m.colour = "teal")));
    assert.ok(findings(root, "H1-manifest").some((l) => /extensions\/notes\/manifest\.json: unknown field "colour"/.test(l)));
  });

  test("a version that is not x.y.z", () => {
    const root = tree(({ manifest }) => manifest((m) => (m.version = "1.0")));
    assert.ok(findings(root, "H1-manifest").some((l) => /version is not semver/.test(l)));
  });

  test("a command id outside the extension's prefix", () => {
    const root = tree(({ manifest }) => manifest((m) => (m.commands[0].id = "other.add")));
    assert.ok(findings(root, "H1-manifest").some((l) => /is not prefixed with "notes\."/.test(l)));
  });

  test("registries not regenerated after a manifest change", () => {
    const root = tree(({ manifest }) => manifest((m) => (m.name = "Notebook")), { regenerate: false });
    expectOnly(root, "H1-generated", /registry\.gen\.ts: does not match .*manifest content differs/);
  });

  test("an extension importing the API's code", () => {
    const root = tree(({ edit }) =>
      edit("extensions/notes/server.ts", 'from "@workdock/shared";', 'from "@workdock/shared";\nimport { list } from "../../packages/api/src/repos/notes.js";'),
    );
    expectOnly(root, "H1-imports", /extensions\/notes\/server\.ts:2: imports "\.\.\/\.\.\/packages\/api\/src\/repos\/notes\.js"/);
  });
});

describe("H2: commands", () => {
  test("declared but registered on neither side", () => {
    const root = tree(({ manifest }) =>
      manifest((m) => m.commands.push({ id: "notes.pin", title: "Pin", permission: "notes.write", invalidates: [], activity: "none" })),
    );
    const lines = findings(root, "H2-commands");
    assert.ok(lines.some((l) => /no ext\.command registration/.test(l)));
    assert.ok(lines.some((l) => /no palette\.register registration/.test(l)));
  });

  test("registered without its result schema", () => {
    const root = tree(({ edit }) => edit("extensions/notes/server.ts", "{ args: NoteAddArgs, result: NoteSchema }", "{ args: NoteAddArgs }"));
    expectOnly(root, "H2-commands", /server\.ts:\d+ notes\.add: ext\.command without a result schema/);
  });

  test("a when expression on a context key nobody declares", () => {
    const root = tree(({ manifest }) => manifest((m) => (m.commands[0].when = "project.open && selection.size > 1")));
    expectOnly(root, "H2-when", /when uses "selection\.size"/);
  });
});

describe("H3: permissions and data access", () => {
  test("a route that declares neither a permission nor public", () => {
    const root = tree(({ edit }) => edit("packages/api/src/routes/notes.ts", '{ config: { public: true } }', "{}"));
    expectOnly(root, "H3-permissions", /routes\/notes\.ts:\d+ GET \/api\/health: route declares neither config\.permission nor config\.public/);
  });

  test("a permission that is not in the map", () => {
    const root = tree(({ manifest }) => manifest((m) => (m.routes[0].permission = "notes.admin")));
    assert.ok(findings(root, "H3-permissions").some((l) => /permission "notes\.admin" is not in/.test(l)));
  });

  test("a public route that is not one of the public routes", () => {
    const root = tree(({ edit }) => edit("packages/api/src/routes/notes.ts", '"/api/health"', '"/api/status"'));
    expectOnly(root, "H3-permissions", /route is public but is not one of PUBLIC_ROUTES/);
  });

  test("a role named outside the permission map", () => {
    const root = tree(({ write }) => write("packages/api/src/routes/check.ts", 'export const isBoss = (role: string) => role === "owner";\n'));
    expectOnly(root, "H3-role-literals", /routes\/check\.ts:1: role literal "owner"/);
  });

  test("a query outside the repositories", () => {
    const root = tree(({ write }) =>
      write("packages/api/src/routes/raw.ts", 'import pg from "pg";\nexport const read = (db: pg.Pool) => db.query("SELECT 1");\n'),
    );
    const lines = findings(root);
    assert.ok(lines.length >= 2);
    for (const line of lines) assert.match(line, /^H3-tenant-scope packages\/api\/src\/routes\/raw\.ts:[12]: database query outside/);
  });

  test("a repository function without a TenantCtx", () => {
    const root = tree(({ edit }) => edit("packages/api/src/repos/notes.ts", "list(ctx: TenantCtx)", "list(ctx: { db: TenantCtx[\"db\"] })"));
    expectOnly(root, "H3-tenant-scope", /repos\/notes\.ts:\d+ list: first parameter is not a TenantCtx/);
  });

  test("a repository touching a table it does not own", () => {
    const root = tree(({ edit }) => edit("packages/api/src/repos/notes.ts", "FROM notes WHERE", "FROM notes JOIN projects p ON true WHERE"));
    expectOnly(root, "H3-repositories", /statement touches projects, which notes\.ts does not own/);
  });

  test("a repository without its owns header", () => {
    const root = tree(({ edit }) => edit("packages/api/src/repos/notes.ts", "// owns: notes\n", ""));
    expectOnly(root, "H3-repositories", /no "\/\/ owns:" header/);
  });
});

describe("H4: the client cache", () => {
  test("a query key not built from cache/keys.ts", () => {
    const root = tree(({ edit }) => edit("packages/client/src/views/Notes.tsx", "useQuery(keys.notes(ws))", 'useQuery({ family: "notes.list", ws })'));
    expectOnly(root, "H4-query-keys", /views\/Notes\.tsx:\d+: useQuery key is not built from cache\/keys\.ts/);
  });

  test("a write without invalidates, or invalidating an unknown family", () => {
    const root = tree(({ edit }) => edit("packages/client/src/views/Notes.tsx", '["notes.list"]', '["notes.all"]'));
    expectOnly(root, "H4-invalidates", /invalidates "notes\.all", which is not a key family/);
    const bare = tree(({ edit }) => edit("packages/client/src/views/Notes.tsx", '{ invalidates: ["notes.list"] }', "{}"));
    assert.ok(findings(bare, "H4-invalidates").some((l) => /useMutation without invalidates/.test(l)));
  });

  test("fetch outside api/http.ts", () => {
    const root = tree(({ write }) => write("packages/client/src/views/Raw.tsx", 'export const load = () => fetch("/api/w/x/notes");\n'));
    expectOnly(root, "H4-fetch", /views\/Raw\.tsx:1: fetch outside packages\/client\/src\/api\/http\.ts/);
  });

  test("a GET answer with an id but no type", () => {
    const root = tree(({ edit }) => edit("packages/shared/src/schemas/note.ts", '  type: Type.Literal("note"),\n', ""));
    expectOnly(root, "H4-entity-shape", /GET \/api\/w\/:ws\/notes: .*NoteSchema has id but no type literal/);
  });
});

describe("H5: the activity log", () => {
  test("a server command that does not say whether it is recorded", () => {
    const root = tree(({ manifest }) => manifest((m) => delete m.commands[0].activity));
    const lines = findings(root);
    assert.ok(lines.some((l) => /^H5-activity .*server command declares no "activity"/.test(l)), lines.join("\n"));
  });

  test("a client command that declares activity", () => {
    const root = tree(({ manifest, edit }) => {
      manifest((m) => (m.commands[0].runs = "client"));
      edit("extensions/notes/server.ts", '  ext.command("notes.add", { args: NoteAddArgs, result: NoteSchema }, async () => ({ type: "note", id: "n", text: "" }));\n', "");
    });
    assert.ok(findings(root, "H5-activity").some((l) => /a command that runs in the client declares "activity"/.test(l)));
  });
});
