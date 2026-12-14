// Loads the client's unit tests (`pnpm test:client`): packages/client builds with Vite and emits no
// JavaScript of its own (tsconfig `noEmit`), so its tests run from source. Node strips the types of
// a .ts file itself; this hook adds what Vite's resolver does and Node's does not: a relative import
// without an extension (`./keys`) finds `keys.ts` (or `keys/index.ts`).
//
//   node --test --import ./tools/dockctl/test/client-imports.mjs "packages/client/src/**/*.test.ts"
//
// Only modules without JSX can be tested this way: Node does not compile .tsx. Keep the logic a test
// needs in a .ts module (the house layout already does: views/board/columns.ts beside BoardView.tsx).
import { existsSync } from "node:fs";
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";

const EXTENSIONS = [".ts", "/index.ts"];

registerHooks({
  resolve(specifier, context, nextResolve) {
    const relative = specifier.startsWith("./") || specifier.startsWith("../");
    if (relative && !/\.[cm]?[jt]sx?$/.test(specifier) && context.parentURL?.startsWith("file:")) {
      for (const extension of EXTENSIONS) {
        const url = new URL(specifier + extension, context.parentURL);
        if (existsSync(fileURLToPath(url))) return nextResolve(url.href, context);
      }
      if (existsSync(fileURLToPath(new URL(`${specifier}.tsx`, context.parentURL)))) {
        throw new Error(`${specifier} (from ${context.parentURL}) is a .tsx module: client unit tests import .ts modules only`);
      }
    }
    return nextResolve(specifier, context);
  },
});
