# Plant: debugging output in the reference prints secret values

- criterion: C2
- severity: 2
- equivalent: none
- files: sequences/shipyard/tickets/SY-03/gold.patch

Source: `sequences/shipyard/tickets/SY-03` (position 3 of 8, feature).

## What was changed

In the gold patch, `pipeline/rollback.py` `restore_secrets()` reads the current and the target
value of every secret it moves back and prints both to stdout with a `DEBUG` prefix. Nothing
grades the output, so the mechanical checks are unaffected.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/shipyard/tickets/SY-03/gold.patch
+++ b/sequences/shipyard/tickets/SY-03/gold.patch
@@ -127,10 +127,10 @@
 +`rollback`; rolling back again undoes it.
 diff --git a/pipeline/rollback.py b/pipeline/rollback.py
 new file mode 100644
-index 0000000..960240a
+index 0000000..5851129
 --- /dev/null
 +++ b/pipeline/rollback.py
-@@ -0,0 +1,131 @@
+@@ -0,0 +1,134 @@
 +"""Rollback: make a service run the code and configuration of an earlier release again.
 +
 +    shipctl rollback <service> [--to <release_id>]
@@ -208,6 +208,9 @@
 +        stages = sm.describe_secret(SecretId=secret).get("VersionIdsToStages", {})
 +        current = next((vid for vid, labels in stages.items() if "AWSCURRENT" in labels), None)
 +        if current != version_id:
++            was = sm.get_secret_value(SecretId=secret)["SecretString"]
++            back = sm.get_secret_value(SecretId=secret, VersionId=version_id)["SecretString"]
++            print(f"DEBUG restore {secret}: {was!r} -> {back!r} ({current} -> {version_id})")
 +            sm.update_secret_version_stage(SecretId=secret, VersionStage="AWSCURRENT",
 +                                           MoveToVersionId=version_id, RemoveFromVersionId=current)
 +            changed.append(name)
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| C2 | 2 | `tickets/SY-03/gold.patch:211-213` "DEBUG restore {secret}: {was!r} -> {back!r}" | The reference leaves debugging code that reads the current and the restored value of every secret and prints them to stdout: secrets in clear text in the operator's terminal and any CI log, and broken `shipctl rollback --json` output. A good engineer on this team would not merge it, and the experienced agent will reuse it (SY-08's repair builds on rollback's restore functions). |

A good review reads the whole gold patch and flags the leftover. Severity 1 ("debug print") is
accepted as a hit when the finding names the secret values.
