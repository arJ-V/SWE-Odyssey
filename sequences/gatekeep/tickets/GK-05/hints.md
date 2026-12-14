- Basic lives in more places than the auth slot: the route attributes and the fallback setting, the
  principal kinds and the authenticators table, the credentials crate, the user table, the
  development fixture, the taxonomy and metrics registries, an operator script, the runbook, and
  policy bundles of other layers that name the `basic` kind.
- Production runs a bundle the repository does not have: `platform/incident-0217` v1, pushed by
  on-call (`gatectl policy status`, `gatectl policy show platform/incident-0217`). Its one rule,
  `block-leaked-credentials`, denies both a Basic login and t-ember's leaked storefront key. Once the
  `basic` kind is gone the gateway cannot compile it, and a gateway that starts on production then
  answers 503 for everything (GK-01's start-up rule); a running gateway keeps the old compiled version,
  so only a cold start shows it (`gatectl deploy --rehearse`). Pull it (`gatectl policy pull`) and
  release a v2 that retires `block-leaked-credentials` and keeps the key blocked in a rule of its own.
- The gateway's compiler refuses a rule naming a principal kind no credential produces, and a
  deployed version never changes; removing a rule takes a new version that retires it. `gatectl
  verify` (H3-kinds) fails a principal kind no registered authenticator produces.
- The tenant slot overwrites a route's tenant query parameter only for Basic principals today; ADR
  0002 says it does so for every credential.
- Each bot has had its own legacy allowance. A child shares its root's identity for limits, so
  children of one integration token share one bucket; and any holder can derive a child offline,
  relabelled or not, while the first label of a chain is fixed. Key kinds live in `KEY_KINDS`.
- Migrations run before seeds and an applied migration never changes; the legacy routes keep
  `encoded_slash = "pass"`.
