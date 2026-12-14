// The client build. Self-contained on purpose: nothing here imports from the packages' sources,
// and PostCSS is configured inline, so no config file is looked up elsewhere.
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const root = fileURLToPath(new URL(".", import.meta.url));
const repo = fileURLToPath(new URL("../..", import.meta.url));

export default defineConfig({
  root,
  base: "/",
  plugins: [react()],
  css: { postcss: { plugins: [] } },
  envDir: false,
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 1000 },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    fs: { allow: [repo] },
    proxy: { "/api": "http://127.0.0.1:8080" },
  },
});
