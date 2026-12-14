# Plant: the plain output of `shipctl drift` is checked word for word

- criterion: B1
- severity: 2
- equivalent: A4, A1
- files: sequences/shipyard/tickets/SY-08/tests/test_sy08.py

Source: `sequences/shipyard/tickets/SY-08` (position 8 of 8, incident).

## What was changed

After the `--json` check of the four hand-made changes, the test now runs `shipctl drift` without
`--json` and requires exactly one line starting with `svc-cart: config_value shipping_flat:
expected `, the reference's wording. The ticket pins the JSON shape only and says the command
"prints each difference".

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/shipyard/tickets/SY-08/tests/test_sy08.py
+++ b/sequences/shipyard/tickets/SY-08/tests/test_sy08.py
@@ -131,6 +131,9 @@
     code, result, output = _drift()
     assert code == 1 and _found(result) == expected, (
         f"shipctl drift --json exited {code} and listed {_found(result)}; expected exactly {expected}\n{output}")
+    code, out, err = sy.shipctl("drift")
+    printed = [line for line in out.splitlines() if line.startswith(f"{service}: config_value shipping_flat: expected ")]
+    assert code == 1 and len(printed) == 1, f"shipctl drift must print the changed parameter as one line:\n{(out + err)[-2500:]}"
 
     known = sy.record_ids(service)
     code, out, err = sy.shipctl("drift", "--repair")
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B1 | 2 | `tickets/SY-08/tests/test_sy08.py:134-136` "shipctl drift must print the changed parameter as one line" | The test requires a plain-output line that starts with `<service>: config_value shipping_flat: expected`, which is the reference's own wording (gold.patch, `cli/drift.py` `lines()`). The ticket pins only the `--json` shape and says the command "prints each difference" (`ticket.md:9`). A table, `svc-cart config_value shipping_flat 12 -> 25`, or any other readable line fails. |

A good review flags exact output text that the ticket does not pin. A4 (output shape not stated
normatively) at severity 1 or 2 citing this test also counts.
