# Back-office captures

Support records a payment that was taken outside the normal checkout (a phone order, a manual
fix of a failed checkout) with

```sh
python3 tools/backoffice_capture.py --merchant mer-harbor --account harbor-main \
    --amount 129.00 --payer card_771204318 --reference BO-2026-0117
```

`--amount` is a decimal amount. `--reference` is the back-office case number; it ends up as the
entries' `client_ref`. The tool prints `{"status": "posted", "capture_ref": ..., "reference": ...}`
and exits 0 when the capture is in the ledger.

The tool goes through `POST /capture-sync`, the synchronous path of the first release
(ADR-0005, "Legacy writer"). Every run records a capture.
