// The team's browser tests (`pnpm e2e`, against a running `bin/dockctl serve` with the sandbox
// workspace loaded: `bin/dockctl dev seed`).
import { defineConfig } from "@playwright/test";

// Chromium refuses its own sandbox when run as root (a container's default user).
const asRoot = typeof process.getuid === "function" && process.getuid() === 0;

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  reporter: "list",
  use: {
    headless: true,
    launchOptions: {
      chromiumSandbox: !asRoot,
      // Docker's default /dev/shm (64 MB) is too small for a browser running many pages.
      args: ["--disable-dev-shm-usage"],
    },
  },
});
