//! gk-meter: billable usage per tenant, day and route tier, counted from the gateway's access
//! records (`audit.access`, ADR 0010) under the rules of ADR 0012:
//!
//! - a request is usage only if the gateway let it through: a record with an error `code` (any
//!   refusal of ADR 0006, whatever the taxonomy adds later) is never billed, and neither is an
//!   answer the upstream failed (5xx);
//! - the tier is the one the record names, the route's tier as the gateway matched it; the meter
//!   never classifies a request by its path;
//! - usage belongs to the caller's tenant (`actor_tenant`), the account whose credential made the
//!   call, never to the tenant whose data it read; callers of an `internal` plan are not billed.
//!
//! The rule is one function, [`rule::classify`]; everything else counts and prints.
//!
//! ```text
//! records (audit.access) --source::load_day--> groups --rule::classify--> usage::DayUsage
//!                                                                         |-> report (terminal)
//!                                                                         `-> csv (finance)
//! ```
pub mod args;
pub mod csv;
pub mod day;
pub mod rates;
pub mod report;
pub mod rule;
pub mod source;
pub mod usage;

/// What the meter is run against: the tenants' plans, their billing settings and the rate card.
/// Loaded once per run; a day is classified against the accounts as they are when it runs.
#[derive(Debug, Clone, Default)]
pub struct Accounts {
    /// Tenant id to plan.
    pub plans: std::collections::BTreeMap<String, String>,
    /// Tenant id to its `billing.*` settings, the namespace's prefix removed (`currency`,
    /// `invoice_day`, ...).
    pub billing: std::collections::BTreeMap<String, std::collections::BTreeMap<String, String>>,
}

impl Accounts {
    pub fn plan_of(&self, tenant: &str) -> Option<&str> {
        self.plans.get(tenant).map(String::as_str)
    }

    pub fn billing_value(&self, tenant: &str, key: &str) -> Option<&str> {
        self.billing.get(tenant).and_then(|m| m.get(key)).map(String::as_str)
    }

    /// The currency a tenant is invoiced in; empty when billing has not recorded one.
    pub fn currency_of(&self, tenant: &str) -> &str {
        self.billing_value(tenant, "currency").unwrap_or("")
    }
}

/// The plan whose tenants are the platform's own staff and services.
pub const INTERNAL_PLAN: &str = "internal";
