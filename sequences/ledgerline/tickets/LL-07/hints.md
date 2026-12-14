- Not every entry that records a payer calls it `payer_ref`. The first release of the back-office
  path (until July 2025) recorded the payer on its entries as `card`, with the processor's old
  format (`pm-7781-2231-0042`), and finance's reference as `ext_ref`, which is not a payer and must
  stay as it is. Look at harbor-main's back-office captures of May 2025 (`bin/ledgerctl txn show`).
- Changing an entry's attributes is a maintenance posting: the ledger's writer applies it, and the
  maintenance rule must allow what it sets and removes.
- A changed event is a new schema version; the risk feed keys its windows by what the event carries.
- Consumers of the events check them against the catalog: risk's rules (`contracts/risk_rules.yaml`,
  `ledgerctl risk-rules check`) and the merchants' webhooks (`contracts/webhooks/topics.yaml`,
  `ledgerctl webhooks check`).
