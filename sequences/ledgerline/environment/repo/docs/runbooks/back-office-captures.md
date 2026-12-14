# Back-office captures

Support records a payment that was taken outside the normal checkout (a phone order, a manual
fix of a failed checkout) with

```sh
python3 tools/backoffice_capture.py --merchant mer-devshop --account devshop-main \
    --amount 129.00 --payer card_771204318 --reference BO-2026-0117
```

`--amount` is a decimal amount. `--reference` is finance's reference for the capture, from its
adjustment sheet; it is kept as `reference` on the transaction (`source: backoffice`). The tool
prints `{"status": "posted", "capture_ref": ..., "reference": ...}` and exits 0 when the capture
is in the ledger.

Finance keeps an adjustment sheet per financial year (ADR-0010) and runs it through the tool at
month end. The tool goes through `POST /capture-sync` (ADR-0005, "The back-office writer").
Every run records a capture.
