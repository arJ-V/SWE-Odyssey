# Runbook: fault drills

To rehearse what happens when the store refuses a write, send a scan that carries a drill:

```sh
tools/emit_scan.py --parcel PG-900001 --type in_transit --facility HAM-H1 --drill fail_once
```

`"drill": "fail_once"` in the payload makes the first attempt to store that event fail with
`TransientStoreError`, exactly as a throttled DynamoDB call does (`model/drills.py`). Nothing is
written by the failed attempt. The next attempt to store the same event goes through. The drill
is remembered per function instance, so after a redeploy the same event fails once again.

A transient failure is not the event's fault. The event must be stored once the store takes
writes again, and it has no place in quarantine.

Scanners never send `drill`; the schemas allow it so that drills go through the real path.
