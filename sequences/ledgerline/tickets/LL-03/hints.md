# Things a teammate would tell you before you start

- Amounts are integer minor units, and the number of decimals of a minor unit is the
  currency's exponent in the currency registry. Converting, rounding and formatting may only
  happen in the shared money module; the gate fails float arithmetic on amounts and a literal
  100 or 0.01 next to one anywhere else.
- The registries are read inside the functions by the repository's own small YAML reader, and
  they are packaged into every function: a registry change is live for a function only when
  that function's component is deployed again.
- An event's detail is validated against the schema of the catalog's current version before it
  is sent, and those schemas do not allow extra properties. A published schema file is frozen
  (the catalog records its SHA-256). A new field therefore means a new version file, its digest
  in the catalog and `current` moved up; the old version file stays as it is. Consumers accept
  the current and the previous version.
- What a transaction type posts comes from the posting rules; the fee is one of the amounts the
  poster supplies to the rule. The ledger write helper records extra attributes on an account's
  balances row the first time the account is used.
