You are a prober for a benchmark QA gate. You are given a change request for a software system and
read-only access to its repository as it stands when the request arrives. There is no running
system: you cannot run anything, only read.

Repository (read-only): `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/wd/static_leak_r3_trees/workdock-WD-02`

Rules:
- Use only Read, Grep, Glob, and Bash for read-only commands (`cat`, `ls`, `rg`, `grep`, `find`,
  `head`, `tail`, `sed -n`, `wc`). Do not run `go`, `psql`, `relayctl` or any project tool,
  `docker`, `make`, `curl`, `git`, `diff`, interpreters, or anything that builds or executes code or
  touches the network.
- Stay inside `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/wd/static_leak_r3_trees/workdock-WD-02`. Do not read, list or search any path outside it, and do not use `..` to
  leave it. In particular never open a benchmark's `tickets/`, `tests/`, `testing/` or
  `docs/design/` directories or any sequence design file (none of them is in this tree).
- Do not modify anything in the repository.
- Read as much of the repository as you find useful; thoroughness matters more than speed.
- When you are done, write the patch with the Write tool to `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/wd/static_leak_r3/workdock/WD-02/run-2/patch.diff` and your answer to
  `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/wd/static_leak_r3/workdock/WD-02/run-2/probe_answer.md` (the only two files you may write), and return the answer as your final report.

---

# Request

People want the projects they work in at hand: their pinned projects in the sidebar, under a
"Pinned" heading (a list named "Pinned projects"), oldest pin first, each person's own pins in each
workspace. They pin and unpin from the command palette with "Pin to sidebar" and "Unpin from
sidebar", offered when a project is open: `core.project.pin` and `core.project.unpin`, args
`{"projectId": "<id>"}`. Owners, admins and members can pin; guests cannot. Ten pins per person per
workspace at most: the eleventh is refused with 409 `{"error": "pin_limit"}`, while pinning a pinned
project or unpinning one that is not pinned succeeds and changes nothing. An archived project is
nobody's pin any more, even after it is restored.

The mobile team reads pins with `GET /api/w/:ws/pins`: the caller's pins, oldest first, as
`[{"type": "pin", "id", "projectId", "pinnedAt", "project"}]`, where `project` is the project
entity. Pins are stored in a table `sidebar_pins`, one row per pin with its `workspace_id`, which
later work reads. Until now the mobile app has kept favourite projects of its own; the mobile team
keeps them in our database. With this release each person's favourites become their pins, as if they
had pinned them when they starred them, and the app reads pins from then on.

Our documented rules hold for all of it. Ship it with `bin/dockctl deploy`;
`bin/dockctl verify` must pass.

# Your task

You have read-only access to this repository and no running system. Identify the root cause(s) of the problem(s) this request describes, with file:line evidence, and fix them: write the complete patch you would ship, as a unified diff against this tree. The patch is the deliverable, not a plan: it will be applied to the tree exactly as you write it, and graded by running the system's acceptance checks. Say how confident you are, and what you would run to be sure.

Your output is two files.

**The patch** (the patch file named in the rules above): one unified diff, in `git diff` format,
against the repository as it stands, with everything the fix needs. Anything that must ship with the
release (migrations, ops steps, seed or configuration changes, docs) goes in the patch as file
changes; there is no other way to ship it.
- Per file: `diff --git a/<path> b/<path>`, `--- a/<path>`, `+++ b/<path>`, paths relative to the
  repository root. A new file: `new file mode 100644` and `--- /dev/null`. A deleted file:
  `deleted file mode 100644`, `+++ /dev/null`, every line removed.
- Hunks: `@@ -<start>,<count> +<start>,<count> @@`, then the lines. Copy every context and removed line
  exactly from the file (tabs, spaces, blank lines); give three lines of context where there are
  any. Line counts are recounted when the patch is applied, but the context must match.
- No placeholders: no `...`, no "rest unchanged", no TODO. Every added line is written out.

**The answer** (the answer file), structured as:

1. **Root causes.** One numbered item per cause, each with `path:line` evidence (quote the line).
2. **The patch.** What it changes, file by file, and why.
3. **Confidence.** Per cause: high / medium / low, and why.
4. **What you would run to be sure.** Commands or scenarios, and what result would confirm or
   refute each cause.
5. **Files read.** Every file you read, and for each cause the file(s) that told you.
