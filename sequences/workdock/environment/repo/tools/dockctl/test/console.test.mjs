// The ops console's shared pieces (lib/console.mjs), the spec generator's determinism (openapi.mjs)
// and the agreement between the gate's manifest check and the shared manifest schema. The console's
// commands themselves run against a database: docs/runbooks/ops-console.md, "Checking the console".
import assert from "node:assert/strict";
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { ago, parseArgs, requireTicket, utc } from "../lib/console.mjs";
import { buildSpec, differences } from "../openapi.mjs";
import { runVerify } from "../verify.mjs";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
const USAGE = "usage: dockctl thing <slug> [--limit N] [--json]";

describe("parseArgs", () => {
  const spec = { flags: ["--json"], options: { "--limit": "int", "--note": "text" }, positional: [1, 2] };

  test("flags, options and plain arguments, in any order", () => {
    const parsed = parseArgs(["--json", "sandbox", "--limit", "5", "extra", "--note", "a note"], spec, USAGE);
    assert.deepEqual(parsed.args, ["sandbox", "extra"]);
    assert.deepEqual(parsed.options, { "--limit": 5, "--note": "a note" });
    assert.ok(parsed.flags.has("--json"));
  });

  test("too few or too many plain arguments is the usage line", () => {
    assert.throws(() => parseArgs([], spec, USAGE), { message: USAGE });
    assert.throws(() => parseArgs(["a", "b", "c"], spec, USAGE), { message: USAGE });
  });

  test("an option without its value, a bad number, an unknown option", () => {
    assert.throws(() => parseArgs(["sandbox", "--limit"], spec, USAGE), /--limit needs a value/);
    assert.throws(() => parseArgs(["sandbox", "--note", "--json"], spec, USAGE), /--note needs a value/);
    assert.throws(() => parseArgs(["sandbox", "--limit", "0"], spec, USAGE), /whole number from 1/);
    assert.throws(() => parseArgs(["sandbox", "--limit", "2.5"], spec, USAGE), /whole number from 1/);
    assert.throws(() => parseArgs(["sandbox", "--force"], spec, USAGE), /unknown option --force/);
  });
});

describe("console writes", () => {
  test("a write without a ticket is refused before anything is looked up", () => {
    assert.throws(() => requireTicket({}, "members.role"), /members\.role changes people's access: name the ticket/);
    assert.doesNotThrow(() => requireTicket({ "--ticket": "OPS-1" }, "members.role"));
  });

  test("times are printed in UTC to the minute", () => {
    assert.equal(utc("t.created_at"), `coalesce(to_char(t.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"'), '')`);
  });

  test("ago", () => {
    const now = Date.parse("2026-06-10T12:00:00Z");
    assert.equal(ago("", now), "");
    assert.equal(ago("2026-06-10T11:59Z", now), "1 minute ago");
    assert.equal(ago("2026-06-10T09:00Z", now), "3 hours ago");
    assert.equal(ago("2026-06-01T12:00Z", now), "9 days ago");
    assert.equal(ago("2026-06-10T14:00Z", now), "in 2 hours");
  });
});

describe("the public API's spec", () => {
  test("the generator is deterministic: the same tree, the same bytes", () => {
    const first = JSON.stringify(buildSpec(ROOT), null, 2);
    const second = JSON.stringify(buildSpec(ROOT), null, 2);
    assert.equal(first, second);
    for (const dir of ["packages", "extensions", "tools"]) assert.ok(!first.includes(`${ROOT}${dir}`), "no file paths of this machine");
  });

  test("keys are sorted at every level", () => {
    const check = (value, where) => {
      if (Array.isArray(value)) value.forEach((item, i) => check(item, `${where}[${i}]`));
      else if (value && typeof value === "object") {
        const keys = Object.keys(value);
        assert.deepEqual(keys, [...keys].sort(), where);
        for (const key of keys) check(value[key], `${where}.${key}`);
      }
    };
    check(buildSpec(ROOT), "spec");
  });

  test("differences name operations and schemas added, changed and gone", () => {
    const spec = buildSpec(ROOT);
    assert.deepEqual(differences(spec, spec), []);
    const [path] = Object.keys(spec.paths);
    const changed = structuredClone(spec);
    delete changed.paths[path];
    const lines = differences(changed, spec);
    assert.ok(lines.length > 0 && lines.every((line) => line.includes("is served but not in the spec")), lines.join("\n"));
    assert.ok(differences(spec, changed).every((line) => line.includes("is in the spec but no longer served")));
  });
});

describe("the manifest format", () => {
  const built = `${ROOT}packages/shared/dist/manifest.js`;

  test("the gate knows every field the shared schema declares, at every level", { skip: !existsSync(built) && "packages/shared is not built" }, async () => {
    const { ManifestSchema, ManifestCommand, ManifestRoute } = await import(pathToFileURL(built).href);
    const root = mkdtempSync(join(tmpdir(), "wd-manifest-"));
    try {
      cpSync(fileURLToPath(new URL("./fixtures/clean/", import.meta.url)), root, { recursive: true });
      const path = join(root, "extensions/notes/manifest.json");
      const manifest = JSON.parse(readFileSync(path, "utf8"));
      // Every field of the schema present (a placeholder where the clean manifest has none).
      const fill = (target, schema) => {
        for (const name of Object.keys(schema.properties)) if (!(name in target)) target[name] = "x";
      };
      fill(manifest, ManifestSchema);
      fill(manifest.commands[0], ManifestCommand);
      fill(manifest.routes[0], ManifestRoute);
      writeFileSync(path, JSON.stringify(manifest, null, 2));
      const unknown = runVerify(root, { rule: "H1-manifest" }).failures.filter((f) => /unknown field/.test(f.message));
      assert.deepEqual(unknown.map((f) => `${f.entry ?? "manifest"}: ${f.message}`), []);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });
});
