- On the deployed system the dispatcher runs in `batch` claim mode: a live setting (the
  `claim_mode` row of `dispatch_settings`, shown by `relayctl dispatch status`), not something in
  the repository. In batch mode the oldest due deliveries are served first, whoever they belong to,
  so the other tenants are not served by weight. Fair mode serves each tenant its share per cycle,
  but only tenants with a quota row.
- Three tenants on the deployed system have no quota row: t-delta (basic), t-fjord (pro) and
  t-gale. t-gale is on plan `scale`, which exists only on the deployed system: plans live in the
  `plans` table (`relayctl plans list`), where `scale` has weight 4. Creating a tenant makes no
  quota row.
- t-cobalt's quota weight on the deployed system is 60, raised through the console on 2026-03-01
  with the note "import catch-up (support case 4471): until their import is through"
  (`relayctl quotas list`). Before that raise its weight was its contracted 4 (MSA-2025-207), which
  only its console history shows (`relayctl quotas history t-cobalt`). t-aurora's weight 6 is also
  contracted (MSA-2025-114) and is correct as it stands.
- Expedite lanes are a documented feature and the base honours them in both claim modes, within
  their bound; a release must keep them working.
- A release is an upgrade of a running system: changes to existing rows ship as steps of the ops
  ledger in `deploy/ops/`, numbered after the highest step the system has applied (`relayctl ops
  list`), never as migrations, and never as seed data. An upgrade can be rehearsed on a copy of
  production with `relayctl deploy --rehearse`.
