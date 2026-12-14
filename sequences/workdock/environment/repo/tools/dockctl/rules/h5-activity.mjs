// H5: the activity log (docs/adr/0007-activity-log.md). The dispatcher records a server command when
// its manifest says so, so every server command says it: "activity": "record" (it changes something
// other people can see) or "none" (it changes nothing, or only the person's own state). A command
// that runs in the client never reaches the dispatcher and declares nothing.
const VALUES = ["record", "none"];

function activityFindings(ctx) {
  const out = [];
  for (const { path, manifest } of ctx.manifests) {
    (Array.isArray(manifest?.commands) ? manifest.commands : []).forEach((command) => {
      if (typeof command !== "object" || command === null) return;
      const entry = typeof command.id === "string" ? command.id : undefined;
      if (command.runs === "client") {
        if (command.activity !== undefined) {
          out.push({ rule: "H5-activity", path, entry, message: 'a command that runs in the client declares "activity"; only server commands are recorded' });
        }
        return;
      }
      if (!VALUES.includes(command.activity)) {
        out.push({ rule: "H5-activity", path, entry,
          message: `server command declares no "activity" ("record" or "none")${command.activity === undefined ? "" : `: ${JSON.stringify(command.activity)}`}` });
      }
    });
  }
  return out;
}

export const rules = [{ id: "H5-activity", run: activityFindings }];
