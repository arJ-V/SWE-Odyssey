Partners' batch jobs keep hammering the order and file routes, and one tenant's export run slowed
everyone's downloads last week. We need rate limits by route tier.

Add them as one limiter named `tier_rate` in `gateway/limits.toml`, whose `params` hold a table per
tier with `per_minute` and `burst`, so ops can retune the numbers with a deploy:

| Tier | Limit |
|---|---|
| standard | 120 a minute per caller, in bursts of up to 20 |
| bulk | 10 a minute per tenant (all of a tenant's callers together), in bursts of up to 2 |
| legacy | 30 a minute per caller, in bursts of up to 5 |

A caller is the credential presented. A request over its limit is answered 429 with our error code
`rate_limited` and a `Retry-After` in whole seconds until it could succeed. Tenants must be able to
see their own throttling in their console's audit view: which limit, by name, and how many seconds
to wait. It is a limit like our others, our documented rules still hold for it, and the admin routes keep
the limit they have.
