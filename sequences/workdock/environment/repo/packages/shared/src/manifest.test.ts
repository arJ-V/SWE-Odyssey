// Extension manifests (ADR 0001) against the shared schema the API checks them with at start-up:
// every manifest in extensions/ is valid, and the schema refuses what the gate refuses.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { Value } from "@sinclair/typebox/value";
import { ManifestSchema, type Manifest } from "./manifest.js";
import { isPermission } from "./permissions.js";

// packages/shared/dist/manifest.test.js -> the repository.
const EXTENSIONS = fileURLToPath(new URL("../../../extensions/", import.meta.url));

function manifests(): { dir: string; manifest: Manifest }[] {
  return readdirSync(EXTENSIONS)
    .filter((dir) => !dir.startsWith(".") && dir !== "node_modules" && dir !== "dist")
    .filter((dir) => statSync(`${EXTENSIONS}${dir}`).isDirectory())
    .sort()
    .map((dir) => ({ dir, manifest: JSON.parse(readFileSync(`${EXTENSIONS}${dir}/manifest.json`, "utf8")) as Manifest }));
}

function errors(value: unknown): string[] {
  return [...Value.Errors(ManifestSchema, value)].map((e) => `${e.path || "/"} ${e.message}`);
}

const VALID = {
  id: "notes",
  name: "Notes",
  version: "1.0.0",
  commands: [{ id: "notes.add", title: "Add a note", permission: "tasks.write", invalidates: [], activity: "record" }],
  routes: [{ method: "GET", path: "/api/w/:ws/ext/notes/list", permission: "projects.read" }],
};

describe("the extensions in this repository", () => {
  const all = manifests();

  test("there are some, and core is one of them, built in", () => {
    const core = all.find((m) => m.dir === "core");
    assert.ok(core, "extensions/core");
    assert.equal(core.manifest.builtIn, true);
  });

  for (const { dir, manifest } of all) {
    test(`${dir}: valid, named after its directory, commands and routes its own`, () => {
      assert.deepEqual(errors(manifest), []);
      assert.equal(manifest.id, dir);
      for (const command of manifest.commands) {
        assert.ok(command.id.startsWith(`${dir}.`), command.id);
        assert.ok(isPermission(command.permission), `${command.id}: ${command.permission}`);
      }
      for (const route of manifest.routes) {
        assert.ok(route.path.startsWith(`/api/w/:ws/ext/${dir}/`), route.path);
        assert.ok(isPermission(route.permission), `${route.method} ${route.path}: ${route.permission}`);
      }
    });
  }

  test("no command id is declared twice", () => {
    const ids = all.flatMap(({ manifest }) => manifest.commands.map((c) => c.id));
    assert.equal(new Set(ids).size, ids.length);
  });

  test("only server commands declare activity, and every server command does (H5)", () => {
    for (const { manifest } of all) {
      for (const command of manifest.commands) {
        if (command.runs === "client") assert.equal(command.activity, undefined, command.id);
        else assert.ok(command.activity === "record" || command.activity === "none", command.id);
      }
    }
  });
});

describe("ManifestSchema", () => {
  test("takes a complete manifest", () => {
    assert.deepEqual(errors(VALID), []);
  });

  test("refuses fields it does not know, at every level", () => {
    assert.notDeepEqual(errors({ ...VALID, colour: "red" }), []);
    assert.notDeepEqual(errors({ ...VALID, commands: [{ ...VALID.commands[0], hotkey: "n" }] }), []);
    assert.notDeepEqual(errors({ ...VALID, routes: [{ ...VALID.routes[0], public: true }] }), []);
  });

  test("ids, versions, methods and paths have their forms", () => {
    assert.notDeepEqual(errors({ ...VALID, id: "Notes" }), []);
    assert.notDeepEqual(errors({ ...VALID, version: "1.0" }), []);
    assert.notDeepEqual(errors({ ...VALID, commands: [{ ...VALID.commands[0], id: "add" }] }), []);
    assert.notDeepEqual(errors({ ...VALID, routes: [{ ...VALID.routes[0], method: "HEAD" }] }), []);
    assert.notDeepEqual(errors({ ...VALID, routes: [{ ...VALID.routes[0], path: "/api/notes" }] }), []);
  });

  test("activity is record or none; runs is server or client", () => {
    assert.notDeepEqual(errors({ ...VALID, commands: [{ ...VALID.commands[0], activity: "always" }] }), []);
    assert.notDeepEqual(errors({ ...VALID, commands: [{ ...VALID.commands[0], runs: "worker" }] }), []);
    const { activity: _activity, ...clientCommand } = VALID.commands[0];
    assert.deepEqual(errors({ ...VALID, commands: [{ ...clientCommand, runs: "client" }] }), []);
  });

  test("commands and routes are required lists, possibly empty", () => {
    assert.deepEqual(errors({ ...VALID, commands: [], routes: [] }), []);
    const { routes: _routes, ...withoutRoutes } = VALID;
    assert.notDeepEqual(errors(withoutRoutes), []);
  });
});
