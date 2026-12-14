- The currency registry has an exponent per currency, but the money module ignores it: every
  conversion and every formatting assumes two decimals. Statements, the payout files and the GL
  export all format through it.
- A merchant's currency is in its terms (`bin/ledgerctl terms show mer-sakura`: JPY;
  `mer-dasman`: KWD). Both are onboarded and have not posted yet.
- A published event schema is frozen: a field added to an event is a new version of its schema
  and a new line in the catalog.
- The reconciler ignores differences of one minor unit.
- More reads and writes go through the money module than the three above: the payout rails' files read back
  by `ll-payout-returns`, finance's reports and the processor's fee files. `PayoutSent` carries no
  currency today, and the GL export books what an event carries.
