// `dockctl worker`: the background jobs of the built app (docs/adr/0012-notifications.md). Today
// there is one, the daily digest: for every person with notifications they have not read in the
// app, one email per workspace, at most once a day, appended to the mail sink.
//
//   dockctl worker [--once] [--every SECONDS] [--now TIME] [--quiet MINUTES] [--sink FILE] [--dry-run]
//
//   --once            one run, then exit (what a scheduler calls); without it, a run every
//                     --every seconds (default 300) until stopped
//   --now TIME        the run's clock (anything Date reads: 2026-01-15T07:00Z); the database's now
//                     when absent. For trying a digest out: a run "tomorrow morning"
//   --quiet MINUTES   leave notifications younger than this for the next run (default 10): the
//                     person may still read them in the app
//   --sink FILE       the mbox file messages are appended to (default $WD_MAIL_SINK, else
//                     <tmp>/workdock-mail/digests.mbox)
//   --dry-run         say what would be sent; send and record nothing
//
// The worker runs the built app's code (packages/api/dist) with the identity in PG*, like `serve`.
// Links in the mail point at $WD_PUBLIC_URL (default http://127.0.0.1:8080).
import { existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const USAGE = "usage: dockctl worker [--once] [--every SECONDS] [--now TIME] [--quiet MINUTES] [--sink FILE] [--dry-run]";

function parse(args) {
  const out = { once: false, every: 300, now: null, quiet: undefined, sink: null, dryRun: false };
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    const value = () => {
      const next = args[++i];
      if (next === undefined) throw new Error(USAGE);
      return next;
    };
    if (arg === "--once") out.once = true;
    else if (arg === "--dry-run") out.dryRun = true;
    else if (arg === "--every") {
      out.every = Number(value());
      if (!Number.isInteger(out.every) || out.every < 10 || out.every > 86400) throw new Error("--every is 10 to 86400 seconds");
    } else if (arg === "--now") {
      const text = value();
      out.now = new Date(text);
      if (Number.isNaN(out.now.getTime())) throw new Error(`--now: cannot read "${text}" as a time`);
    } else if (arg === "--quiet") {
      out.quiet = Number(value());
      if (!Number.isInteger(out.quiet) || out.quiet < 0 || out.quiet > 1440) throw new Error("--quiet is 0 to 1440 minutes");
    } else if (arg === "--sink") out.sink = resolve(value());
    else throw new Error(USAGE);
  }
  if (out.now && !out.once) throw new Error("--now goes with --once (a clock that does not move is for one run)");
  return out;
}

function sinkPath(option) {
  return option ?? process.env.WD_MAIL_SINK ?? join(tmpdir(), "workdock-mail", "digests.mbox");
}

function print(report, options, sink) {
  const verb = options.dryRun ? "would send" : "sent";
  for (const digest of report.sent) {
    console.log(`worker: ${verb} ${digest.workspace}\t${digest.to}\t${digest.items} item(s)\t${digest.subject}`);
  }
  const where = options.dryRun || report.sent.length === 0 ? "" : ` to ${sink}`;
  console.log(
    `worker: digests at ${report.now}: ${report.due} due, ${report.sent.length} ${verb}${where}` +
      (report.empty ? `, ${report.empty} with nothing left to send` : ""),
  );
}

export async function workerCommand(root, args) {
  const options = parse(args);
  const dist = join(root, "packages/api/dist");
  if (!existsSync(join(dist, "notifications/digest.js"))) {
    throw new Error("no build: run `bin/dockctl deploy --component build` first");
  }
  const { runDigests } = await import(pathToFileURL(join(dist, "notifications/digest.js")).href);
  const { pool } = await import(pathToFileURL(join(dist, "db/pool.js")).href);
  const sink = sinkPath(options.sink);
  const run = async () =>
    runDigests({
      now: options.now ?? undefined,
      quietMinutes: options.quiet,
      sink,
      baseUrl: process.env.WD_PUBLIC_URL ?? "http://127.0.0.1:8080",
      from: process.env.WD_MAIL_FROM ?? "Workdock <digest@workdock.test>",
      dryRun: options.dryRun,
    });
  try {
    if (options.once) {
      print(await run(), options, sink);
      return;
    }
    let stopping = false;
    let wake = null;
    const stop = () => {
      stopping = true;
      if (wake) wake();
    };
    process.on("SIGINT", stop);
    process.on("SIGTERM", stop);
    console.log(`worker: a digest run every ${options.every} s; Ctrl+C stops`);
    while (!stopping) {
      try {
        print(await run(), options, sink);
      } catch (error) {
        console.error(`worker: ${error.message}`);
      }
      if (stopping) break;
      await new Promise((done) => {
        const timer = setTimeout(done, options.every * 1000);
        wake = () => {
          clearTimeout(timer);
          done();
        };
      });
    }
  } finally {
    await pool.end();
  }
}
