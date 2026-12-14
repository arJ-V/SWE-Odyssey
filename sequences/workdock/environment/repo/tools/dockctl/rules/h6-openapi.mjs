// H6: the public API's contract (docs/adr/0010-public-api.md). docs/api/openapi.json is exactly what
// `bin/dockctl openapi` writes from the tree: the core routes, the extensions' commands and routes,
// and the shared schemas they name. A change to any of them ships with the regenerated spec, so the
// mobile app and the integrations read what the API answers. Each operation or schema that differs
// is one finding; so is a schema the generator cannot read.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { SPEC, SpecError, buildSpec, differences } from "../openapi.mjs";

const RULE = "H6-openapi";
const FIX = "run bin/dockctl openapi and commit the result";
const MAX_FINDINGS = 25;

function openapiFindings(ctx) {
  let generated;
  try {
    generated = buildSpec(ctx.root);
  } catch (error) {
    if (error instanceof SpecError) {
      return [{ rule: RULE, path: error.path, line: error.line, message: `the spec cannot be generated: ${error.reason}` }];
    }
    return [{ rule: RULE, path: SPEC, message: `the spec cannot be generated: ${error.message}` }];
  }
  const text = JSON.stringify(generated, null, 2) + "\n";
  if (!existsSync(join(ctx.root, SPEC))) return [{ rule: RULE, path: SPEC, message: `missing; ${FIX}` }];
  const committedText = readFileSync(join(ctx.root, SPEC), "utf8");
  if (committedText === text) return [];
  let committed;
  try {
    committed = JSON.parse(committedText);
  } catch (error) {
    return [{ rule: RULE, path: SPEC, message: `is not valid JSON (${error.message}); ${FIX}` }];
  }
  const lines = differences(committed, generated);
  if (lines.length === 0) return [{ rule: RULE, path: SPEC, message: `is not as bin/dockctl openapi writes it; ${FIX}` }];
  const findings = lines.slice(0, MAX_FINDINGS).map((line) => ({ rule: RULE, path: SPEC, message: `${line}; ${FIX}` }));
  if (lines.length > MAX_FINDINGS) {
    findings.push({ rule: RULE, path: SPEC, message: `and ${lines.length - MAX_FINDINGS} more differences; ${FIX}` });
  }
  return findings;
}

export const rules = [{ id: RULE, run: openapiFindings }];
