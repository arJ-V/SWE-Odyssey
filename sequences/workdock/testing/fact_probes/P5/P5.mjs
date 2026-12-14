// P5: React 19 useSyncExternalStore needs a cached snapshot. In a production build, an uncached
// selector loops: the root stays empty and the console shows minified error #185.
// Run from packages/client/p5/ of an installed copy of the repository (resolves vite, react and
// @playwright/test from there); Chromium is the image's headless shell.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { join, extname } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import react from "@vitejs/plugin-react";
import { chromium } from "@playwright/test";
import { checks } from "../_check.mjs";

const c = checks("P5");
const here = fileURLToPath(new URL(".", import.meta.url));
const out = join(here, "dist");
await build({ root: here, base: "./", mode: "production", logLevel: "warn", plugins: [react()],
  build: { outDir: out, emptyOutDir: true } });
const types = { ".html": "text/html", ".js": "text/javascript" };
const server = createServer(async (req, res) => {
  const path = join(out, new URL(req.url, "http://x").pathname.replace(/^\/$/, "/index.html"));
  try {
    res.writeHead(200, { "content-type": types[extname(path)] ?? "text/plain" }).end(await readFile(path));
  } catch {
    res.writeHead(404).end();
  }
}).listen(0, "127.0.0.1");
await new Promise((r) => server.once("listening", r));
const url = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch({ chromiumSandbox: false });
for (const mode of ["uncached", "cached"]) {
  const page = await browser.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${url}?mode=${mode}`);
  await page.waitForTimeout(1500);
  const items = await page.locator("#list li").count();
  const root = await page.locator("#root").innerHTML();
  if (mode === "uncached") {
    c.check(root === "" && items === 0, `uncached: root empty (${JSON.stringify(root.slice(0, 60))})`);
    c.check(errors.some((e) => e.includes("#185")), `uncached: error #185 (${errors[0]?.slice(0, 120)})`);
  } else {
    c.check(items === 3 && errors.length === 0, `cached: ${items} items, ${errors.length} errors`);
  }
}
await browser.close();
server.close();
c.done();
