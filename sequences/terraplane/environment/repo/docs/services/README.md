# Service pages

One page per service in `catalog/services.yaml`: what its stacks own, what its data is and how it is
classed (ADR 0011), who reads its outputs (ADR 0014), the grants its stacks make (ADR 0018), its
settings, and the rules for changing it. Services added in 2026 also have an on-call runbook in
`docs/runbooks/service-<name>.md`; the six older services' on-call rules live with their teams, and
their pages here cover the infrastructure.

| Service | Owner | Tier | Environments | Page | Runbook |
|---|---|---|---|---|---|
| platform | team-platform | 0 | dev, prod | [platform.md](platform.md) | `docs/runbooks/platform-on-call.md` |
| payments | team-payments | 1 | dev, prod | [payments.md](payments.md) | |
| notify | team-messaging | 2 | dev, prod | [notify.md](notify.md) | |
| search | team-discovery | 2 | dev, prod | [search.md](search.md) | |
| billing-export | team-finance | 2 | dev, prod | [billing-export.md](billing-export.md) | |
| audit | team-security | 1 | prod | [audit.md](audit.md) | |
| pricing | team-pricing | 1 | dev, prod | [pricing.md](pricing.md) | `docs/runbooks/service-pricing.md` |
| identity | team-identity | 1 | dev, prod | [identity.md](identity.md) | `docs/runbooks/service-identity.md` |
| checkout | team-commerce | 1 | dev, prod | [checkout.md](checkout.md) | `docs/runbooks/service-checkout.md` |
| media | team-content | 2 | dev, prod | [media.md](media.md) | `docs/runbooks/service-media.md` |
| fraud | team-risk | 1 | dev, prod | [fraud.md](fraud.md) | `docs/runbooks/service-fraud.md` |
| reconciliation | team-finance | 1 | dev, prod | [reconciliation.md](reconciliation.md) | `docs/runbooks/service-reconciliation.md` |
| email | team-engagement | 2 | dev, prod | [email.md](email.md) | `docs/runbooks/service-email.md` |

The catalog is the authority for owner, tier and environments; if this table disagrees with it, the
table is wrong.

## Writing a page

- Start from the stack's code, not from memory: every module call, its resource and its name pattern.
- Say what each store holds in the team's own words, then map it onto a class in a "Data classes" table.
- List every reader of the stack's outputs with the outputs it uses, and every grant other stacks make
  to the service's resources. `bin/planectl graph --readers <env>/<service>` is the check.
- Describe settings by name and by how they differ between environments; `stack.yaml` holds the values.
- Describe the code, never the account: no values read from running resources, no identifiers of live
  objects, no copies of reports (ADR 0016, `docs/runbooks/planectl-commands.md`).
- Update the page in the change that changes what it describes.
