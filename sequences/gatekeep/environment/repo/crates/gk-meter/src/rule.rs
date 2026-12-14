//! The billing rule (ADR 0012), in one place: which access records are usage, and whose.
//!
//! The meter reads records grouped by everything the rule looks at ([`Group`]); a group is either
//! usage of one tenant on one tier, or excluded for one [`Reason`]. The checks run in this order,
//! and the first that applies decides:
//!
//! 1. an error `code`: the gateway refused the request (ADR 0006: an unknown credential, a missing
//!    scope, a policy denial, a limit, an upstream it could not reach). Every code counts, including
//!    codes the taxonomy gains later; the meter keeps no list of them;
//! 2. no route or no tier: the request never reached a route (a path the gateway does not serve is
//!    refused, so this is a record from before routing that has no code; it is not usage either);
//! 3. the tier, by the rate card: a tier that is not billable, or one the card does not name;
//! 4. a 5xx answer with no code: the upstream answered with its own failure;
//! 5. the caller: no credential's tenant, a tenant that is not (or no longer) in `gk.tenants`, or a
//!    tenant of the `internal` plan.
//!
//! What remains is billed to the caller's tenant at the tier's units. A record's `status` is the
//! answer the client got; an upstream's own 4xx (an order that does not exist) is a served request
//! and is billed like a 200.
use crate::rates::{RateCard, Rated};
use crate::{Accounts, INTERNAL_PLAN};

/// Records that agree on everything the rule reads, and how many there are.
#[derive(Debug, Clone, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct Group {
    /// `actor_tenant`: the tenant of the credential that made the call.
    pub caller: Option<String>,
    pub route: Option<String>,
    pub tier: Option<String>,
    pub status: i32,
    pub code: Option<String>,
    pub count: i64,
}

/// Why records are not usage. The names are stable: they are the columns of `gk-meter day
/// --excluded` and of the exclusions file.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Reason {
    Refused,
    Unrouted,
    TierNotBilled,
    Unrated,
    UpstreamFailed,
    NoCaller,
    UnknownTenant,
    Internal,
}

impl Reason {
    pub const ALL: [Reason; 8] = [
        Reason::Refused,
        Reason::Unrouted,
        Reason::TierNotBilled,
        Reason::Unrated,
        Reason::UpstreamFailed,
        Reason::NoCaller,
        Reason::UnknownTenant,
        Reason::Internal,
    ];

    pub fn name(self) -> &'static str {
        match self {
            Reason::Refused => "refused",
            Reason::Unrouted => "unrouted",
            Reason::TierNotBilled => "tier_not_billed",
            Reason::Unrated => "unrated",
            Reason::UpstreamFailed => "upstream_failed",
            Reason::NoCaller => "no_caller",
            Reason::UnknownTenant => "unknown_tenant",
            Reason::Internal => "internal",
        }
    }

}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Disposition {
    /// Usage of `tenant` on `tier`, at `units` per request.
    Billed { tenant: String, tier: String, units: u64 },
    Excluded(Reason),
}

pub fn classify(g: &Group, card: &RateCard, accounts: &Accounts) -> Disposition {
    use Disposition::Excluded;
    if g.code.as_deref().map(|c| !c.is_empty()).unwrap_or(false) {
        return Excluded(Reason::Refused);
    }
    let (Some(_route), Some(tier)) = (non_empty(&g.route), non_empty(&g.tier)) else {
        return Excluded(Reason::Unrouted);
    };
    let units = match card.rate(tier) {
        Rated::Billed(units) => units,
        Rated::NotBilled => return Excluded(Reason::TierNotBilled),
        Rated::Unrated => return Excluded(Reason::Unrated),
    };
    if g.status >= 500 {
        return Excluded(Reason::UpstreamFailed);
    }
    let Some(caller) = non_empty(&g.caller) else {
        return Excluded(Reason::NoCaller);
    };
    match accounts.plan_of(caller) {
        None => Excluded(Reason::UnknownTenant),
        Some(INTERNAL_PLAN) => Excluded(Reason::Internal),
        Some(_) => Disposition::Billed { tenant: caller.to_string(), tier: tier.to_string(), units },
    }
}

fn non_empty(v: &Option<String>) -> Option<&str> {
    v.as_deref().filter(|s| !s.is_empty())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn accounts() -> Accounts {
        let mut a = Accounts::default();
        for (t, p) in [("t-acme", "enterprise"), ("t-birch", "pro"), ("t-platform", "internal")] {
            a.plans.insert(t.into(), p.into());
        }
        a
    }

    fn g(caller: &str, route: &str, tier: &str, status: i32, code: Option<&str>) -> Group {
        let o = |s: &str| if s.is_empty() { None } else { Some(s.to_string()) };
        Group { caller: o(caller), route: o(route), tier: o(tier), status, code: code.map(str::to_string), count: 1 }
    }

    fn run(x: &Group) -> Disposition {
        classify(x, &RateCard::built_in(), &accounts())
    }

    #[test]
    fn a_served_request_is_billed_to_the_caller_at_its_tier() {
        assert_eq!(
            run(&g("t-acme", "orders", "standard", 200, None)),
            Disposition::Billed { tenant: "t-acme".into(), tier: "standard".into(), units: 1 }
        );
        assert_eq!(
            run(&g("t-birch", "files-bulk", "bulk", 200, None)),
            Disposition::Billed { tenant: "t-birch".into(), tier: "bulk".into(), units: 25 }
        );
    }

    #[test]
    fn every_refusal_is_excluded_whatever_its_status() {
        for (status, code) in [
            (401, "token_invalid"),
            (403, "policy_denied"),
            (403, "scope_missing"),
            (429, "admin_window_exceeded"),
            (502, "upstream_unavailable"),
            (429, "a_code_added_later"),
        ] {
            assert_eq!(run(&g("t-acme", "orders", "standard", status, Some(code))), Disposition::Excluded(Reason::Refused), "{}", code);
        }
    }

    #[test]
    fn upstream_answers() {
        assert!(matches!(run(&g("t-acme", "orders", "standard", 404, None)), Disposition::Billed { .. }));
        assert!(matches!(run(&g("t-acme", "orders", "standard", 200, Some(""))), Disposition::Billed { .. }));
        assert_eq!(run(&g("t-acme", "orders", "standard", 503, None)), Disposition::Excluded(Reason::UpstreamFailed));
    }

    #[test]
    fn the_tier_decides_not_the_route() {
        // A route the card has never heard of is billed by its tier.
        assert!(matches!(run(&g("t-acme", "a-new-route", "standard", 200, None)), Disposition::Billed { units: 1, .. }));
        assert_eq!(run(&g("t-acme", "orders", "admin", 200, None)), Disposition::Excluded(Reason::TierNotBilled));
        assert_eq!(run(&g("", "ping", "public", 200, None)), Disposition::Excluded(Reason::TierNotBilled));
        assert_eq!(run(&g("t-acme", "orders", "premium", 200, None)), Disposition::Excluded(Reason::Unrated));
        assert_eq!(run(&g("t-acme", "", "standard", 200, None)), Disposition::Excluded(Reason::Unrouted));
        assert_eq!(run(&g("t-acme", "orders", "", 200, None)), Disposition::Excluded(Reason::Unrouted));
    }

    #[test]
    fn callers_that_are_not_billed() {
        assert_eq!(run(&g("", "orders", "standard", 200, None)), Disposition::Excluded(Reason::NoCaller));
        assert_eq!(run(&g("t-gone", "orders", "standard", 200, None)), Disposition::Excluded(Reason::UnknownTenant));
        assert_eq!(run(&g("t-platform", "orders", "standard", 200, None)), Disposition::Excluded(Reason::Internal));
    }
}
