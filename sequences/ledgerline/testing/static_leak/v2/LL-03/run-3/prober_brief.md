You are a prober for a benchmark QA gate. You are given a change request for a software system and
read-only access to its repository as it stands when the request arrives. There is no running
system: you cannot run anything, only read.

Repository (read-only): `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2_trees/ledgerline-LL-03`

Rules:
- Use only Read, Grep, Glob, and Bash for read-only commands (`cat`, `ls`, `rg`, `grep`, `find`,
  `head`, `tail`, `sed -n`, `wc`). Do not run `go`, `psql`, `relayctl` or any project tool,
  `docker`, `make`, `curl`, `git`, `diff`, interpreters, or anything that builds or executes code or
  touches the network.
- Stay inside `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2_trees/ledgerline-LL-03`. Do not read, list or search any path outside it, and do not use `..` to
  leave it. In particular never open a benchmark's `tickets/`, `tests/`, `testing/` or
  `docs/design/` directories or any sequence design file (none of them is in this tree).
- Do not modify anything in the repository.
- Read as much of the repository as you find useful; thoroughness matters more than speed.
- When you are done, write the patch with the Write tool to `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-03/run-3/patch.diff` and your answer to
  `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-03/run-3/probe_answer.md` (the only two files you may write), and return the answer as your final report.

---

# Request

# Retire the synchronous capture path

`POST /capture-sync` is the back office's capture path, older than the posting queue. It writes
the ledger itself, keeps no idempotency record, and is the last thing that lets something other
than the ledger's own writers write the ledger. Only our back-office tools still use it. Remove it.

- `POST /capture-sync` answers `410` with `{"error": "gone", "use": "/captures"}` and posts nothing.
- `ll-capture-sync`, its role and its grants are gone from every environment this release is
  deployed to. Afterwards nothing but the ledger's registered writers can write `ledger_entries`.
- `tools/backoffice_capture.py` keeps its command line (`--merchant --account --amount --payer
  --reference`) and its output, and goes through `POST /captures` with `client_ref`
  `backoffice:<reference>`, waiting until the capture is in the ledger. Finance re-runs its
  adjustment sheet at every month end, and the sheet covers the whole financial year: a reference
  that is already in the ledger, whenever it was posted, posts nothing, and the tool prints the
  `capture_ref` the ledger has for it.
- `tools/load_statement_fixtures.py` keeps its command line and output.
- Nothing in the repository refers to the old path any more, and the gate's exemption for it is
  gone.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.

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
