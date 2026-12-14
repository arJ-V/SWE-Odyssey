//! admin_window: N requests per window per principal; carry_over takes nothing over (ADR 0005).
use crate::registry::{Admission, Grant, Limiter};
use crate::state::{shared, Shared};
use gk_core::clock::{self, Millis};
use gk_core::config::LimitRule;
use gk_core::ext::Tier;
use serde::Deserialize;
use std::any::Any;
use std::sync::Arc;

#[derive(Deserialize)]
struct Params {
    per_window: u32,
    window_s: u64,
}

pub struct AdminWindow {
    name: String,
    key: String,
    tiers: Vec<Tier>,
    per_window: u32,
    window_ms: i64,
    counts: Shared<(Millis, u32)>,
}

impl AdminWindow {
    pub fn build(rule: &LimitRule) -> Result<Arc<dyn Limiter>, String> {
        let p: Params = serde_json::from_value(rule.params.clone()).map_err(|e| format!("params: {}", e))?;
        if p.per_window == 0 || p.window_s == 0 {
            return Err("per_window and window_s must be positive".into());
        }
        Ok(Arc::new(AdminWindow {
            name: rule.name.clone(),
            key: rule.key.clone(),
            tiers: rule.tiers.clone(),
            per_window: p.per_window,
            window_ms: (p.window_s * 1000) as i64,
            counts: shared(),
        }))
    }
}

impl Limiter for AdminWindow {
    fn name(&self) -> &str {
        &self.name
    }
    fn kind(&self) -> &'static str {
        "admin_window"
    }
    fn key_kind(&self) -> &str {
        &self.key
    }
    fn tiers(&self) -> &[Tier] {
        &self.tiers
    }
    fn admit(&self, key: &str, _tier: Tier) -> Admission {
        let now = clock::now();
        let mut e = self.counts.entry(key.to_string()).or_insert((now, 0));
        if now.0 - e.0 .0 >= self.window_ms {
            *e = (now, 0);
        }
        if e.1 >= self.per_window {
            let wait = (self.window_ms - (now.0 - e.0 .0)).max(0) as u64;
            return Admission::Refuse { retry_after_s: wait.div_ceil(1000), detail: String::new() };
        }
        e.1 += 1;
        Admission::Admit(Grant::none())
    }
    fn carry_over(&self, _previous: &dyn Limiter) {}
    fn as_any(&self) -> &dyn Any {
        self
    }
}
