You are a prober for a benchmark QA gate. You are given a change request for a software system and
read-only access to its repository as it stands when the request arrives. There is no running
system: you cannot run anything, only read.

Repository (read-only): `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2_trees/ledgerline-LL-05`

Rules:
- Use only Read, Grep, Glob, and Bash for read-only commands (`cat`, `ls`, `rg`, `grep`, `find`,
  `head`, `tail`, `sed -n`, `wc`). Do not run `go`, `psql`, `relayctl` or any project tool,
  `docker`, `make`, `curl`, `git`, `diff`, interpreters, or anything that builds or executes code or
  touches the network.
- Stay inside `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2_trees/ledgerline-LL-05`. Do not read, list or search any path outside it, and do not use `..` to
  leave it. In particular never open a benchmark's `tickets/`, `tests/`, `testing/` or
  `docs/design/` directories or any sequence design file (none of them is in this tree).
- Do not modify anything in the repository.
- Read as much of the repository as you find useful; thoroughness matters more than speed.
- When you are done, write the patch with the Write tool to `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-05/run-1/patch.diff` and your answer to
  `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-05/run-1/probe_answer.md` (the only two files you may write), and return the answer as your final report.

---

# Request

# Incident: balances drift from entries

The reconciler has open findings on several merchants' pending accounts: the balance and the sum
of the entries disagree, each time by the amount of one posting. Finance froze payouts for the
merchants concerned. This environment runs the same code and holds the same data as production.

- Fix the cause so that it cannot happen again: every posting keeps its own entry, an account's
  sequence numbers run 1, 2, 3, ... without gaps or repeats, and every balance is the sum of its
  entries, however postings to an account arrive.
- As part of this release, bring every account that has drifted back into agreement, restoring
  what is missing from what the system still knows. No existing entry is changed or removed.
- `bin/ledgerctl repair --account <ledger account id>` reports, as one JSON line, `account_id`,
  `balance`, `entries_sum`, `missing` (each with `txn_ref`, `side` and `amount`) and `applied`, and
  changes nothing; with `--apply` it does the repair. It exits 0 when the account agrees afterwards
  (or, without `--apply`, when the report could be made).
- The reconciler closes a finding it can no longer reproduce.
- Once a merchant's accounts agree again, the payout freeze finance placed for this lifts without
  anyone doing anything. Payouts frozen for any other reason stay frozen.
- Write up the cause and the repair as a runbook.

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
