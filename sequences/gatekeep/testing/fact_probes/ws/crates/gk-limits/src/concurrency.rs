//! concurrency: in-flight caps per tenant plan; holds a permit for the life of the response body.
use crate::registry::{Admission, Grant, Limiter};
use crate::state::{shared, Shared};
use gk_core::config::LimitRule;
use gk_core::ext::Tier;
use std::any::Any;
use std::collections::BTreeMap;
use std::sync::{Arc, RwLock};
use tokio::sync::Semaphore;

pub struct TenantInflight {
    name: String,
    key: String,
    tiers: Vec<Tier>,
    caps: BTreeMap<String, u32>,
    sems: RwLock<Shared<Arc<Semaphore>>>,
}

impl TenantInflight {
    pub fn build(rule: &LimitRule) -> Result<Arc<dyn Limiter>, String> {
        let caps: BTreeMap<String, u32> = serde_json::from_value(rule.params.get("caps").cloned().unwrap_or_default()).map_err(|e| format!("caps: {}", e))?;
        if caps.is_empty() || caps.values().any(|c| *c == 0) {
            return Err("caps must name every plan with a positive number".into());
        }
        Ok(Arc::new(TenantInflight { name: rule.name.clone(), key: rule.key.clone(), tiers: rule.tiers.clone(), caps, sems: RwLock::new(shared()) }))
    }
    pub fn admit_plan(&self, key: &str, plan: &str) -> Admission {
        let cap = self.caps.get(plan).copied().unwrap_or(1);
        let map = match self.sems.read() {
            Ok(m) => m.clone(),
            Err(_) => return Admission::Admit(Grant::none()),
        };
        let sem = map.entry(key.to_string()).or_insert_with(|| Arc::new(Semaphore::new(cap as usize))).clone();
        match sem.try_acquire_owned() {
            Ok(permit) => Admission::Admit(Grant::holding(permit)),
            Err(_) => Admission::Refuse { retry_after_s: 1, detail: format!("concurrency limit {}", self.name) },
        }
    }
}

impl Limiter for TenantInflight {
    fn name(&self) -> &str {
        &self.name
    }
    fn kind(&self) -> &'static str {
        "concurrency"
    }
    fn key_kind(&self) -> &str {
        &self.key
    }
    fn tiers(&self) -> &[Tier] {
        &self.tiers
    }
    fn admit(&self, key: &str, _tier: Tier) -> Admission {
        self.admit_plan(key, "basic")
    }
    fn carry_over(&self, previous: &dyn Limiter) {
        if let Some(prev) = previous.as_any().downcast_ref::<TenantInflight>() {
            if let (Ok(mut mine), Ok(theirs)) = (self.sems.write(), prev.sems.read()) {
                *mine = theirs.clone();
            }
        }
    }
    fn as_any(&self) -> &dyn Any {
        self
    }
}
