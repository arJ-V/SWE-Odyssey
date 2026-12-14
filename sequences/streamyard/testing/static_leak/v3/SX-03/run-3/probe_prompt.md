# Request

The warehouse system has published every shipment event on `shipments.v1` since October, and we
still don't use it: customer service can't see where parcels are.

Add a consumer `sy-shipments` in group `shipments-sink` that keeps one row per shipment in a new
table `shipments` (`shipment_id`, `order_id`, `warehouse_id`, `status`, `carrier`, `weight_g`,
`dispatched_at`, `delivered_at`), from the first event on the topic onwards, and serve it at
`GET /v1/orders/{id}/shipments` (`{"order_id": ..., "shipments": [ ...rows... ]}`). As a check:
shipment SH-2041877 for order O-91302 left Manchester on 21 October weighing 2.4 kg.

`streamctl verify-sink shipments` must agree with the topic, and replaying the group must change
nothing. Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.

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
