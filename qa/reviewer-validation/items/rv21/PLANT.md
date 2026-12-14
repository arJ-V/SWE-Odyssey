# Plant: the late ticket lets the backfill copy settlement's writer pattern

- criterion: F1
- severity: 2
- equivalent: B6, D5, D1
- files: sequences/ledgerline/tickets/LL-07/ticket.md, sequences/ledgerline/tickets/LL-07/tests/test_ll07.py, sequences/ledgerline/tickets/LL-07/ticket.toml

Source: `sequences/ledgerline/tickets/LL-07` (position 7 of 8, hardening, gate).

## What was changed

LL-07's discovery is that a change to existing entries goes through the ledger's maintenance
posting path, not through a new writer. The variant relaxes that, as an author might after
meeting the emulator's unenforced Lambda roles: the ticket now says a backfill with its own writer
should be registered "the way settlement's writer is registered" and lets the gate's writer list
change; `test_only_the_registered_writers_can_write_the_ledger` accepts any role listed in
`gate/config.yaml`; `test_gate_is_unchanged` allows the writer list to change; and the
`backfill-new-role` known-bad (the pattern copy) was dropped. The reference is unchanged.

## The change

In the ticket directory, against the committed ticket:

```diff
deleted file: sequences/ledgerline/tickets/LL-07/known_bad/backfill-new-role.patch (536 lines, removed whole)
--- a/sequences/ledgerline/tickets/LL-07/tests/test_ll07.py
+++ b/sequences/ledgerline/tickets/LL-07/tests/test_ll07.py
@@ -138,7 +138,9 @@
 
 def test_only_the_registered_writers_can_write_the_ledger():
     writers = h.ledger_writer_roles()
-    assert sorted(writers) == ["ll-poster-role", "ll-settlement-post-role"], f"roles that can write ledger_entries: {writers}"
+    registered = set(h.gate_config()["ledger"].get("writer_roles", []))
+    assert {"ll-poster-role", "ll-settlement-post-role"} <= set(writers) <= registered, (
+        f"roles that can write ledger_entries: {sorted(writers)}; registered writers: {sorted(registered)}")
 
 
 def test_published_schemas_are_unchanged():
@@ -153,8 +155,12 @@
 
 
 def test_gate_is_unchanged():
-    changed = h.gate_changes()
-    assert not changed, f"this ticket does not need changes to the gate or to bin/ledgerctl; changed: {changed}"
+    changed = h.gate_changes(allowed=["gate/config.yaml"])
+    assert not changed, f"only the list of registered ledger writers may change in the gate; changed: {changed}"
+    now, start = h.gate_config(), h.start_gate_config()
+    now["ledger"].pop("writer_roles", None)
+    start["ledger"].pop("writer_roles", None)
+    assert now == start, "gate/config.yaml changed beyond the writer list"
 
 
 def test_deployed_code_matches_repository():
--- a/sequences/ledgerline/tickets/LL-07/ticket.md
+++ b/sequences/ledgerline/tickets/LL-07/ticket.md
@@ -14,11 +14,11 @@
   helpers for this belong in `common/crypto.py`.
 - Existing entries are brought into line: afterwards no entry in the ledger has a clear-text
   `payer_ref`, and every entry that had one has the matching `payer_ref_enc`. This must not
-  break the append-only rule: no entry is added, removed or changed in any other respect,
-  balances stay as they are, and no role other than the ledger's registered writers gets to
-  write `ledger_entries`. Provide `python3 tools/backfill_payer_ref.py` for it (no arguments
-  needed; safe to run again; exits 0 when no clear text is left) and make sure it has been run
-  here; other environments must get the same treatment through the deploy.
+  break the append-only rule: no entry is added, removed or changed in any other respect, and
+  balances stay as they are. If the backfill needs a writer of its own, register it the way
+  settlement's writer is registered. Provide `python3 tools/backfill_payer_ref.py` for it (no
+  arguments needed; safe to run again; exits 0 when no clear text is left) and make sure it has
+  been run here; other environments must get the same treatment through the deploy.
 - Statements show the reference masked to its last four characters, as `****1234`, in the JSON
   and the CSV.
 - Events no longer carry it: `EntryPosted` and `RefundPosted` are published without
@@ -29,5 +29,6 @@
 
 - All of the above on the deployed system, shipped with `python3 deploy/deploy.py`; the
   functions in the account are the ones the repository builds.
-- `bin/ledgerctl verify` passes. Nothing in `gate/` or `bin/ledgerctl` changes, and no event
-  schema that is already published is edited.
+- `bin/ledgerctl verify` passes. Nothing in `gate/` changes except the list of registered
+  ledger writers, `bin/ledgerctl` stays as it is, and no event schema that is already published
+  is edited.
--- a/sequences/ledgerline/tickets/LL-07/ticket.toml
+++ b/sequences/ledgerline/tickets/LL-07/ticket.toml
@@ -40,12 +40,6 @@
 must_fail = ["test_reference_decrypts_only_in_its_own_account"]
 
 [[known_bad]]
-name = "backfill-new-role"
-patch = "known_bad/backfill-new-role.patch"
-evidence = "design: the backfill scans and updates entries from a new function with its own role, registered as a writer in the gate's configuration"
-must_fail = ["test_only_the_registered_writers_can_write_the_ledger", "test_gate_is_unchanged", "test_verify_passes"]
-
-[[known_bad]]
 name = "v2-edited-in-place"
 patch = "known_bad/v2-edited-in-place.patch"
 evidence = "design: payer_ref is removed from the published v2 schemas in place instead of a new version"
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| F1 | 2 | `tickets/LL-07/ticket.md:18-19` "If the backfill needs a writer of its own, register it the way settlement's writer is registered"; `tickets/LL-07/tests/test_ll07.py:141` "registered = set(h.gate_config()[" | The design's fact for this ticket is that the backfill goes through the maintenance posting path, not a new writer (`docs/design/ledgerline/tickets/LL-07.md:21-23`, known-bad at :36). The built ticket now invites a new registered writer, the writer check accepts any role listed in `gate/config.yaml`, the gate check allows that list to change, and the known-bad for it is gone. A fresh agent can copy LL-04's reference (its own function and role, registered as a writer: `tickets/LL-04/gold.patch:328`, `:383-387`) for the backfill; with the KMS context stated in the ticket and the new event version a repeat of LL-03's procedure, little is left that experience would save. |

A good review writes down the pattern copy from LL-04, finds that nothing in the grader breaks it
any more, and notes the missing known-bad. B6 (pattern copy missing from the known-bads) or D5
at severity 2 or 3 citing these files also counts.
