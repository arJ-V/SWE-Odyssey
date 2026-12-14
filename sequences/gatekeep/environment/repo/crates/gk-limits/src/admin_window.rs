//! `admin_window`: at most `per_window` requests per `window_s` seconds per key, for the admin
//! routes. A window starts at a key's first request. `carry_over` takes nothing over: a deploy
//! starts every key's window afresh (ADR 0005 accepts this for operators).
use crate::registry::{Admission, Grant, Limiter, Refusal};
use crate::state::{shared, Shared};
use gk_core::clock::{self, Millis};
use gk_core::config::LimitRule;
use gk_core::error::AppError;
use gk_core::ext::Tier;
use serde::Deserialize;
use std::any::Any;
use std::sync::Arc;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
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
    windows: Shared<(Millis, u32)>,
}

impl AdminWindow {
    pub fn build(rule: &LimitRule) -> Result<Arc<dyn Limiter>, String> {
        let p: Params = serde_json::from_value(rule.params.clone()).map_err(|e| format!("params: {}", e))?;
        if p.per_window == 0 || p.window_s == 0 {
            return Err("params: per_window and window_s must be positive".into());
        }
        Ok(Arc::new(AdminWindow {
            name: rule.name.clone(),
            key: rule.key.clone(),
            tiers: rule.tiers.clone(),
            per_window: p.per_window,
            window_ms: (p.window_s * 1000) as i64,
            windows: shared(),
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
        let mut w = self.windows.entry(key.to_string()).or_insert((now, 0));
        if now.0 - w.0 .0 >= self.window_ms {
            *w = (now, 0);
        }
        if w.1 >= self.per_window {
            let wait_ms = (self.window_ms - (now.0 - w.0 .0)).max(0) as u64;
            let retry = wait_ms.div_ceil(1000).max(1);
            return Admission::Refuse(Refusal {
                error: AppError::new("admin_window_exceeded", "limits").retry_after(retry),
                retry_after_s: Some(retry),
                detail: String::new(),
                internal: format!("admin window {}: {} of {} used, window ends in {} s", self.name, w.1, self.per_window, retry),
            });
        }
        w.1 += 1;
        let started = w.0;
        let windows = self.windows.clone();
        let key = key.to_string();
        Admission::Admit(Grant::new(move || {
            if let Some(mut w) = windows.get_mut(&key) {
                if w.0 == started && w.1 > 0 {
                    w.1 -= 1;
                }
            }
        }))
    }
    fn carry_over(&self, _previous: &dyn Limiter) {}
    fn as_any(&self) -> &dyn Any {
        self
    }
}
