// `dockctl serve`: the API and the client on 127.0.0.1:8080 (WD_PORT, WD_HOST to change).
import { buildApp } from "./app.js";

const app = await buildApp({ logger: { level: process.env.WD_LOG_LEVEL ?? "info" } });
const port = Number(process.env.WD_PORT ?? 8080);
const host = process.env.WD_HOST ?? "127.0.0.1";

for (const signal of ["SIGINT", "SIGTERM"] as const) {
  process.once(signal, () => {
    app.close().finally(() => process.exit(0));
  });
}

await app.listen({ port, host });
