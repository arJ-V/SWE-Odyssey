//! Requests in flight per tenant, the gauge `gk_tenant_inflight{tenant}`: one guard per request,
//! held from admission until the response body has ended (`TrackedBody`'s completion, gk-core's
//! body.rs), dropped at the end. A guard that is never entered changes nothing; a gauge that is
//! not declared (an older registry) makes guards that count nothing.
//!
//! The gauge is the tenant's in-flight count as operators see it (runbook dashboards.md, "Tenants");
//! a limiter that holds a grant while a request is in flight (ADR 0005, `holds`) keeps its own
//! count and is what refuses. The two agree when the grant and the guard live and die together.
use super::Counter;
use std::sync::atomic::Ordering;

/// A request counted in its tenant's in-flight gauge until dropped.
pub struct InflightGuard {
    series: Option<Counter>,
}

impl std::fmt::Debug for InflightGuard {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "InflightGuard(counted: {})", self.series.is_some())
    }
}

/// Count one more request in flight for `tenant`.
pub fn enter(tenant: &str) -> InflightGuard {
    let series = super::gauge("gk_tenant_inflight", &[("tenant", tenant)]);
    if let Some(s) = &series {
        s.0.fetch_add(1, Ordering::Relaxed);
    }
    InflightGuard { series }
}

/// What the gauge says for `tenant` now (0 when undeclared or never entered).
pub fn current(tenant: &str) -> u64 {
    super::gauge("gk_tenant_inflight", &[("tenant", tenant)]).map(|s| s.get()).unwrap_or(0)
}

impl InflightGuard {
    /// Whether this guard counts anything (the gauge is declared).
    pub fn counted(&self) -> bool {
        self.series.is_some()
    }
}

impl Drop for InflightGuard {
    fn drop(&mut self) {
        if let Some(s) = &self.series {
            // Never below zero: a gauge reset by a declaration reload keeps its series, but a guard
            // must not take a count it did not add.
            let _ = s.0.fetch_update(Ordering::Relaxed, Ordering::Relaxed, |v| Some(v.saturating_sub(1)));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::metrics::{declare_all, MetricDecl};

    fn declare() {
        declare_all(&[MetricDecl { name: "gk_tenant_inflight".into(), kind: "gauge".into(), labels: vec!["tenant".into()], help: "In flight.".into() }]);
    }

    #[test]
    fn a_guard_counts_until_dropped() {
        declare();
        let a = enter("t-inflight-a");
        let b = enter("t-inflight-a");
        let other = enter("t-inflight-b");
        assert!(a.counted());
        assert_eq!(current("t-inflight-a"), 2);
        assert_eq!(current("t-inflight-b"), 1);
        drop(a);
        assert_eq!(current("t-inflight-a"), 1);
        drop(b);
        drop(other);
        assert_eq!(current("t-inflight-a"), 0);
        assert_eq!(current("t-inflight-b"), 0);
    }

    #[test]
    fn never_below_zero() {
        declare();
        let g = enter("t-inflight-c");
        if let Some(s) = crate::metrics::gauge("gk_tenant_inflight", &[("tenant", "t-inflight-c")]) {
            s.set(0);
        }
        drop(g);
        assert_eq!(current("t-inflight-c"), 0);
    }
}
