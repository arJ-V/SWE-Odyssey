We are retiring the nightly dump (`cdcctl dump` and its job in `deploy/schedules.yaml`) now that the
stream is trusted. Once it is gone, the catalogue in the warehouse must stay as fresh as the stream:
every report and export that read the dump's copies keeps working, showing what the storefront
shows, with the same results for past days, and `cdcctl verify-parity` must pass for the tables the
catalogue comes from. The shop must not notice anything. Our documented rules still hold. `cdcctl
verify` must pass, and the change ships with `cdcctl deploy`.
