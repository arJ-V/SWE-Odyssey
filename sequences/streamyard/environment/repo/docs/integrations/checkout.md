# Checkout

Checkout (the commerce platform team) produces every order on **`orders.v2`** from our contract
`orders.v2-value` (ADR 0001): web and app checkout, store tills, and, through checkout's device
gateway, store devices. Six partitions, keyed by store id (ADR 0015).

- Checkout upgrades its producers to a new version of the contract on its own schedule, one
  channel at a time; for a while several writer versions are live at once. Our readers resolve
  all of them.
- `occurred_at` is when the sale was made, in UTC; `source` (from v4) says which device took it.
- Contacts: #checkout-platform. Contract changes go through a pull request on this repository,
  reviewed by both teams.
