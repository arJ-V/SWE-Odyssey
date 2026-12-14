// dockctl: the workdock command line (bin/dockctl runs this with Node 24). See README.md.
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { dbCommand, devCommand, extCommand } from "./db.mjs";
import { deployCommand } from "./deploy.mjs";
import { gen } from "./lib/manifests.mjs";
import { activityCommand } from "./ops.mjs";
import { dev, login, routes, serve } from "./run.mjs";
import { searchCommand } from "./search.mjs";
import { workerCommand } from "./worker.mjs";
import { membersCommand } from "./members.mjs";
import { sessionsCommand } from "./sessions.mjs";
import { tokensCommand } from "./tokens.mjs";
import { workspacesCommand } from "./workspaces.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

const USAGE = `usage: dockctl <command>
  deploy --all | --component deps|db|seed|build   bring the local stack to this tree
  deploy --rehearse [--empty]                      the db and seed steps on a fresh copy of production
                                                   (--empty: on a database with no data) instead
  db migrate [--dir DIR] | db status | db psql     the database
  gen                                              write the generated extension registries
  verify [--json] [--rule ID]                      the repository's rules
  serve [--port N]                                 the built app on 127.0.0.1:8080
  dev                                              the dev loop (Vite and the API in watch mode)
  dev seed                                         load the sandbox workspace (db/dev/) for local work
  login <email> [--port N]                         a wd_session cookie for a directory user
  routes                                           the built app's route table
  openapi [--check]                                write docs/api/openapi.json from the routes, the
                                                   manifests and the shared schemas (--check: compare)
  ext list|enable|disable <slug> [<id>] [--ticket T] [--note TEXT]
                                                   extension switches (ops)
  activity <slug> [--since TIME] [--entity E] [--limit N]
                                                   a workspace's activity log
  activity --ops [<slug>] [--since TIME]           what ops changed with the console
  worker [--once] [--now TIME] [--quiet MINUTES] [--sink FILE] [--dry-run]
                                                   background jobs: the daily notification digest
  search stats <slug> | search reindex <slug>|--all
                                                   the search index (reindex: after changes made by hand)
  workspaces list | workspaces show <slug>         the ops console (docs/runbooks/ops-console.md):
  members list|show|add|role|remove <slug> ...     read-only views, and the writes ops make, each
  sessions list <slug> | sessions end <email> ...  recorded in ops_audit with its --ticket
  tokens list|show|requests|unused|revoke <slug> ...`;

const [command, ...args] = process.argv.slice(2);
try {
  switch (command) {
    case "deploy":
      deployCommand(ROOT, args);
      break;
    case "db":
      dbCommand(ROOT, args);
      break;
    case "gen":
      gen(ROOT);
      break;
    case "verify": {
      // Loaded on use: the rules need `typescript` from node_modules, which `deploy` installs.
      const { verifyCommand } = await import("./verify.mjs");
      process.exitCode = verifyCommand(ROOT, args);
      break;
    }
    case "serve":
      serve(ROOT, args);
      break;
    case "dev":
      if (args.length) devCommand(ROOT, args);
      else dev(ROOT);
      break;
    case "login":
      await login(args);
      break;
    case "routes":
      await routes(ROOT);
      break;
    case "openapi": {
      // Loaded on use, like verify: it reads the sources with `typescript`.
      const { openapiCommand } = await import("./openapi.mjs");
      process.exitCode = openapiCommand(ROOT, args);
      break;
    }
    case "ext":
      extCommand(ROOT, args);
      break;
    case "activity":
      activityCommand(args);
      break;
    case "worker":
      await workerCommand(ROOT, args);
      break;
    case "search":
      searchCommand(args);
      break;
    case "workspaces":
      workspacesCommand(ROOT, args);
      break;
    case "members":
      membersCommand(args);
      break;
    case "sessions":
      sessionsCommand(args);
      break;
    case "tokens":
      await tokensCommand(ROOT, args);
      break;
    default:
      console.error(USAGE);
      process.exitCode = command ? 2 : 0;
  }
} catch (error) {
  console.error(`dockctl ${command}: ${error.message}`);
  process.exitCode = 1;
}
